"""Reservation booking, rate-limited slot availability API, and separate view/cancel tokens."""

from datetime import datetime, timedelta
import hashlib
import hmac
import secrets

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.security.models import SecurityEvent
from apps.security.services import (
    RateLimitBackendError,
    check_rate_limit,
    get_client_ip,
    hash_token,
    log_security_event,
    normalize_and_validate_contact,
    verify_turnstile,
)

from .forms import ReservationForm
from .models import CafeTable, Reservation, ReservationOTP
from .qr import generate_qr_data_uri
from .services import ReservationError, create_reservation, get_available_slots

CANCEL_TOKENS_SESSION_KEY = "res_cancel_tokens_v1"
VERIFIED_CONTACTS_SESSION_KEY = "verified_reservation_contacts_v1"
OTP_EXPIRY_MINUTES = 10
OTP_MAX_ATTEMPTS = 5


@require_http_methods(["GET", "POST"])
def reservation_home_view(request):
    today = timezone.localtime(timezone.now()).date()
    initial_slots = get_available_slots(today, guest_count=2)

    if request.method == "GET":
        table_code = (request.GET.get("table") or "").strip().upper()[:16]
        zone_code = (request.GET.get("zone") or "").strip().upper()[:16]
        selected_table = CafeTable.objects.filter(table_number=table_code, is_active=True).first() if table_code else None
        valid_zones = {choice[0] for choice in CafeTable.SeatingZone.choices}
        initial = {"reservation_date": today.isoformat(), "guest_count": 2}
        if selected_table:
            initial["seating_preference"] = selected_table.seating_zone
            initial["guest_count"] = min(selected_table.capacity, 4)
        elif zone_code in valid_zones:
            initial["seating_preference"] = zone_code
        form = ReservationForm(initial=initial)
        return render(
            request,
            "reservations/reserve.html",
            {"form": form, "slots": initial_slots, "today": today.isoformat(), "selected_table": selected_table},
        )

    client_ip = get_client_ip(request)
    try:
        allowed, _ = check_rate_limit("reservation_create", client_ip or "anon", limit=8, window_seconds=300)
    except RateLimitBackendError:
        return HttpResponse("Security rate-limiting service unavailable.", status=503)

    if not allowed:
        log_security_event("reservation_rate_limited", severity=SecurityEvent.Severity.WARNING, request=request)
        return HttpResponse("Too many reservation attempts. Please wait a few minutes.", status=429)

    turnstile_token = request.POST.get("cf-turnstile-response", "")
    if not verify_turnstile(turnstile_token, client_ip, expected_action="reservation", request=request):
        log_security_event("reservation_turnstile_failed", severity=SecurityEvent.Severity.WARNING, request=request)
        messages.error(request, "Bot verification failed. Please try again.")
        return redirect("reservations:home")

    form = ReservationForm(request.POST)
    if not form.is_valid():
        return render(
            request,
            "reservations/reserve.html",
            {"form": form, "slots": initial_slots, "today": today.isoformat()},
            status=400,
        )

    contact = form.cleaned_data["customer_contact"]
    contact_verified = False
    if getattr(settings, "CONTACT_VERIFICATION_REQUIRED", False):
        verified_contacts = request.session.get(VERIFIED_CONTACTS_SESSION_KEY, [])
        if contact not in verified_contacts:
            messages.error(request, "Contact verification is required before completing this reservation.")
            return render(
                request,
                "reservations/reserve.html",
                {"form": form, "slots": initial_slots, "today": today.isoformat()},
                status=400,
            )
        contact_verified = True

    try:
        reservation, raw_view_token, raw_cancel_token = create_reservation(
            res_date=form.cleaned_data["reservation_date"],
            slot=form.cleaned_data["time_slot"],
            guest_count=form.cleaned_data["guest_count"],
            customer_name=form.cleaned_data["customer_name"],
            customer_contact=contact,
            seating_preference=form.cleaned_data.get("seating_preference", ""),
            notes=form.cleaned_data.get("notes", ""),
            contact_verified=contact_verified,
        )
    except ReservationError as exc:
        messages.error(request, str(exc))
        return render(
            request,
            "reservations/reserve.html",
            {"form": form, "slots": initial_slots, "today": today.isoformat()},
            status=400,
        )

    # Store cancellation token in session keyed by view-token hash so cancel token is NOT in URL
    cancel_map = dict(request.session.get(CANCEL_TOKENS_SESSION_KEY, {}))
    cancel_map[reservation.view_token_hash] = raw_cancel_token
    request.session[CANCEL_TOKENS_SESSION_KEY] = cancel_map
    request.session.modified = True

    messages.success(request, f"Reservation {reservation.reservation_code} created.")
    return redirect("reservations:status", token=raw_view_token)


@require_GET
def reservation_slots_api(request):
    client_ip = get_client_ip(request)
    try:
        allowed, _ = check_rate_limit("reservation_slots", client_ip or "anon", limit=60, window_seconds=60)
    except RateLimitBackendError:
        return JsonResponse({"error": "Service unavailable."}, status=503)

    if not allowed:
        return JsonResponse({"error": "Too many requests."}, status=429)

    date_raw = (request.GET.get("date") or "").strip()
    guests_raw = (request.GET.get("guests") or "2").strip()
    zone = (request.GET.get("zone") or "").strip()[:16]

    try:
        res_date = datetime.strptime(date_raw, "%Y-%m-%d").date()
        guests = max(1, min(int(guests_raw), 10))
    except ValueError:
        return JsonResponse({"error": "Invalid date or guest count."}, status=400)

    slots = get_available_slots(res_date, guests, seating_zone=zone)
    return JsonResponse({"slots": slots})


@require_GET
def reservation_status_view(request, token: str):
    if not token or len(token) > 128:
        raise Http404("Reservation not found.")
    digest = hash_token(token)
    reservation = (
        Reservation.objects.select_related("table")
        .filter(view_token_hash=digest, token_expires_at__gt=timezone.now())
        .first()
    )
    if not reservation:
        raise Http404("Reservation not found.")

    cancel_map = request.session.get(CANCEL_TOKENS_SESSION_KEY, {})
    cancel_token = cancel_map.get(reservation.view_token_hash, "")
    qr_data_uri = generate_qr_data_uri(request.build_absolute_uri())

    return render(
        request,
        "reservations/status.html",
        {
            "reservation": reservation,
            "cancel_token": cancel_token,
            "qr_data_uri": qr_data_uri,
        },
    )


@require_POST
def reservation_cancel_view(request, token: str):
    """Single-use, scoped cancellation token verification."""
    if not token or len(token) > 128:
        raise Http404("Reservation not found.")
    digest = hash_token(token)

    with transaction.atomic():
        reservation = (
            Reservation.objects.select_for_update()
            .filter(cancel_token_hash=digest, token_expires_at__gt=timezone.now(), cancel_token_used=False)
            .first()
        )
        if not reservation:
            raise Http404("Reservation not found or cancellation token already used.")

        try:
            reservation.transition_to(Reservation.Status.CANCELLED)
            reservation.cancel_token_used = True
            reservation.save(update_fields=["cancel_token_used", "updated_at"])
            messages.success(request, "Your reservation has been cancelled.")
        except ValueError:
            messages.error(request, "This reservation can no longer be cancelled.")

    return redirect("reservations:home")


@require_POST
def reservation_otp_send_view(request):
    """Send a single-use, hashed 6-digit OTP for email contact verification when configured."""
    client_ip = get_client_ip(request)
    raw_contact = request.POST.get("customer_contact", "")
    try:
        contact = normalize_and_validate_contact(raw_contact)
    except ValidationError as exc:
        return JsonResponse({"error": exc.messages[0]}, status=400)

    try:
        allowed_ip, _ = check_rate_limit("res_otp_send_ip", client_ip or "anon", limit=5, window_seconds=300)
        allowed_contact, _ = check_rate_limit("res_otp_send_contact", contact, limit=3, window_seconds=600)
    except RateLimitBackendError:
        return JsonResponse({"error": "Security rate-limiting service unavailable."}, status=503)

    if not allowed_ip or not allowed_contact:
        return JsonResponse({"error": "Too many OTP requests. Please wait before trying again."}, status=429)

    if "@" not in contact:
        return JsonResponse(
            {"error": "SMS OTP delivery is not configured. Please verify with an email address."},
            status=503,
        )

    otp_code = f"{secrets.randbelow(1000000):06d}"
    contact_digest = hashlib.sha256(contact.encode("utf-8")).hexdigest()
    otp_digest = hashlib.sha256(f"{contact_digest}:{otp_code}".encode("utf-8")).hexdigest()

    ReservationOTP.objects.create(
        contact_hash=contact_digest,
        otp_hash=otp_digest,
        expires_at=timezone.now() + timedelta(minutes=OTP_EXPIRY_MINUTES),
    )

    try:
        send_mail(
            subject="Your Café Reservation Verification Code",
            message=f"Your verification code is {otp_code}. It expires in {OTP_EXPIRY_MINUTES} minutes.",
            from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "noreply@coffee-cafe.example"),
            recipient_list=[contact],
            fail_silently=False,
        )
    except Exception:
        return JsonResponse({"error": "Verification email service is temporarily unavailable."}, status=503)

    return JsonResponse({"status": "sent", "expires_in_minutes": OTP_EXPIRY_MINUTES})


@require_POST
def reservation_otp_verify_view(request):
    """Verify a single-use, attempt-limited OTP and record verified normalized contact in session."""
    client_ip = get_client_ip(request)
    raw_contact = request.POST.get("customer_contact", "")
    raw_otp = (request.POST.get("otp") or "").strip().replace(" ", "")
    try:
        contact = normalize_and_validate_contact(raw_contact)
    except ValidationError as exc:
        return JsonResponse({"error": exc.messages[0]}, status=400)

    if not raw_otp.isdigit() or len(raw_otp) != 6:
        return JsonResponse({"error": "Enter the 6-digit verification code."}, status=400)

    try:
        allowed, _ = check_rate_limit("res_otp_verify", f"{client_ip}:{contact}", limit=8, window_seconds=300)
    except RateLimitBackendError:
        return JsonResponse({"error": "Security rate-limiting service unavailable."}, status=503)
    if not allowed:
        return JsonResponse({"error": "Too many verification attempts."}, status=429)

    contact_digest = hashlib.sha256(contact.encode("utf-8")).hexdigest()
    expected_digest = hashlib.sha256(f"{contact_digest}:{raw_otp}".encode("utf-8")).hexdigest()
    now = timezone.now()

    with transaction.atomic():
        otp_record = (
            ReservationOTP.objects.select_for_update()
            .filter(contact_hash=contact_digest, is_used=False, expires_at__gt=now)
            .order_by("-created_at")
            .first()
        )
        if not otp_record:
            return JsonResponse({"error": "Verification code expired or not found."}, status=400)

        if otp_record.attempts >= OTP_MAX_ATTEMPTS:
            otp_record.is_used = True
            otp_record.save(update_fields=["is_used"])
            return JsonResponse({"error": "Maximum verification attempts exceeded. Request a new code."}, status=429)

        if not hmac.compare_digest(otp_record.otp_hash, expected_digest):
            otp_record.attempts += 1
            if otp_record.attempts >= OTP_MAX_ATTEMPTS:
                otp_record.is_used = True
            otp_record.save(update_fields=["attempts", "is_used"])
            return JsonResponse({"error": "Invalid verification code."}, status=400)

        otp_record.is_used = True
        otp_record.save(update_fields=["is_used"])

    verified = list(request.session.get(VERIFIED_CONTACTS_SESSION_KEY, []))
    if contact not in verified:
        verified.append(contact)
        request.session[VERIFIED_CONTACTS_SESSION_KEY] = verified[-5:]
        request.session.modified = True

    return JsonResponse({"status": "verified", "customer_contact": contact})
