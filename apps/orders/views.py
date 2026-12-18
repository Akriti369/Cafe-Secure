"""Guest checkout and scoped-token order tracking views."""

from datetime import timedelta
import secrets

from django.conf import settings
from django.contrib import messages
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from apps.cart.services import clear_cart, get_cart_summary
from apps.payments.services import PaymentConfigError, PaymentVerificationError, create_razorpay_order
from apps.security.models import SecurityEvent
from apps.security.services import (
    RateLimitBackendError,
    check_rate_limit,
    generate_scoped_token,
    get_client_ip,
    hash_token,
    log_security_event,
    verify_turnstile,
)

from .coupons import CouponError, calculate_order_totals
from .forms import CheckoutForm
from .models import Order, OrderItem

CHECKOUT_IDEM_SESSION_KEY = "checkout_idem_key_v1"
CHECKOUT_ORDERS_SESSION_KEY = "checkout_orders_v1"


def _generate_order_code() -> str:
    return f"KFI-{timezone.now():%Y%m%d}-{secrets.token_hex(3).upper()}"


def _store_session_order(request, idem_key: str, order: Order, raw_token: str) -> None:
    orders_map = dict(request.session.get(CHECKOUT_ORDERS_SESSION_KEY, {}))
    orders_map[idem_key] = {"order_id": order.id, "tracking_token": raw_token}
    if len(orders_map) > 10:
        oldest_key = next(iter(orders_map))
        orders_map.pop(oldest_key, None)
    request.session[CHECKOUT_ORDERS_SESSION_KEY] = orders_map
    request.session.modified = True


def _is_consistent_order(existing: Order, cleaned_data: dict) -> bool:
    return (
        existing.customer_name == cleaned_data["customer_name"].strip()
        and existing.customer_contact == cleaned_data["customer_contact"].strip()
        and existing.order_type == cleaned_data["order_type"]
        and existing.payment_method == cleaned_data["payment_method"]
        and existing.coupon_code == (cleaned_data.get("coupon_code") or "").strip().upper()
    )


def _resume_session_order(request, existing: Order, raw_token: str):
    if existing.payment_method == Order.PaymentMethod.PAY_AT_CAFE or existing.has_captured_payment():
        if raw_token:
            return redirect("orders:track", token=raw_token)
        messages.info(request, "This order has already been submitted.")
        return redirect("menu:list")

    if existing.status != Order.Status.PENDING_PAYMENT:
        if raw_token:
            return redirect("orders:track", token=raw_token)
        messages.info(request, "This order has already been processed.")
        return redirect("menu:list")

    try:
        payment = create_razorpay_order(existing)
    except PaymentConfigError as exc:
        log_security_event(
            "razorpay_config_error",
            severity=SecurityEvent.Severity.HIGH,
            request=request,
            details={"order_code": existing.order_code, "error_type": type(exc).__name__},
        )
        messages.error(request, "Online payment is temporarily unavailable. Please try again or pay at the café.")
        return redirect("orders:track", token=raw_token) if raw_token else redirect("menu:list")
    except PaymentVerificationError:
        return redirect("orders:track", token=raw_token) if raw_token else redirect("menu:list")

    return render(
        request,
        "payments/razorpay_checkout.html",
        {
            "order": existing,
            "payment": payment,
            "razorpay_key_id": settings.RAZORPAY_KEY_ID,
            "tracking_token": raw_token,
        },
    )


@require_http_methods(["GET", "POST"])
def checkout_view(request):
    cart = get_cart_summary(request)

    if request.method == "GET":
        if not cart["lines"]:
            messages.info(request, "Your shopping bag is empty.")
            return redirect("menu:list")
        idem_key = secrets.token_hex(16)
        request.session[CHECKOUT_IDEM_SESSION_KEY] = idem_key
        form = CheckoutForm(
            initial={
                "idempotency_key": idem_key,
                "order_type": Order.OrderType.PICKUP,
                "payment_method": Order.PaymentMethod.ONLINE,
            }
        )
        return render(request, "orders/checkout.html", {"form": form, "cart": cart})

    client_ip = get_client_ip(request)
    try:
        allowed, _ = check_rate_limit("guest_checkout", client_ip or "anon", limit=10, window_seconds=300)
    except RateLimitBackendError:
        return HttpResponse("Security rate-limiting service unavailable.", status=503)

    if not allowed:
        log_security_event("checkout_rate_limited", severity=SecurityEvent.Severity.WARNING, request=request)
        return HttpResponse("Too many checkout attempts. Please wait a few minutes.", status=429)

    turnstile_token = request.POST.get("cf-turnstile-response", "")
    if not verify_turnstile(turnstile_token, client_ip, expected_action="checkout", request=request):
        log_security_event("checkout_turnstile_failed", severity=SecurityEvent.Severity.WARNING, request=request)
        messages.error(request, "Bot verification failed. Please try again.")
        return redirect("orders:checkout")

    raw_coupon_submitted = (request.POST.get("coupon_code") or "").strip()
    if raw_coupon_submitted:
        try:
            coupon_rl_ok, _ = check_rate_limit("coupon_attempt", client_ip or "anon", limit=15, window_seconds=300)
        except RateLimitBackendError:
            return HttpResponse("Security rate-limiting service unavailable.", status=503)
        if not coupon_rl_ok:
            log_security_event("checkout_coupon_rate_limited", severity=SecurityEvent.Severity.WARNING, request=request)
            return HttpResponse("Too many coupon attempts. Please wait a few minutes.", status=429)

    form = CheckoutForm(request.POST)
    if not form.is_valid():
        if raw_coupon_submitted and "coupon_code" in form.errors:
            log_security_event("checkout_invalid_coupon", severity=SecurityEvent.Severity.INFO, request=request)
        if not cart["lines"]:
            messages.info(request, "Your shopping bag is empty.")
            return redirect("menu:list")
        return render(request, "orders/checkout.html", {"form": form, "cart": cart}, status=400)

    submitted_idem = (form.cleaned_data.get("idempotency_key") or "").strip()[:64]
    session_idem = request.session.get(CHECKOUT_IDEM_SESSION_KEY, "")
    session_orders = request.session.get(CHECKOUT_ORDERS_SESSION_KEY, {})

    # Safe idempotent retry only when current session owns the idempotency key and request matches
    if submitted_idem and submitted_idem in session_orders:
        entry = session_orders[submitted_idem]
        existing = Order.objects.filter(pk=entry.get("order_id"), idempotency_key=submitted_idem).first()
        if existing and _is_consistent_order(existing, form.cleaned_data):
            return _resume_session_order(request, existing, entry.get("tracking_token", ""))
        log_security_event(
            "checkout_idempotency_mismatch",
            severity=SecurityEvent.Severity.WARNING,
            request=request,
        )
        messages.error(request, "Checkout session mismatch. Please review your bag and try again.")
        return redirect("orders:checkout")

    if not cart["lines"]:
        messages.info(request, "Your shopping bag is empty.")
        return redirect("menu:list")

    if not submitted_idem or not session_idem or not secrets.compare_digest(submitted_idem, session_idem):
        log_security_event(
            "checkout_idempotency_unauthorized",
            severity=SecurityEvent.Severity.WARNING,
            request=request,
        )
        messages.error(request, "Checkout session expired. Please review your bag and try again.")
        return redirect("orders:checkout")

    raw_token, token_digest = generate_scoped_token()
    ttl_hours = getattr(settings, "ORDER_TOKEN_TTL_HOURS", 48)
    unpaid_mins = getattr(settings, "ORDER_UNPAID_EXPIRY_MINUTES", 30)
    max_order_paise = getattr(settings, "MAX_ORDER_AMOUNT_PAISE", 5000000)

    try:
        with transaction.atomic():
            fresh_cart = get_cart_summary(request)
            if not fresh_cart["lines"]:
                raise ValueError("Cart became empty or items became unavailable.")
            if fresh_cart["total_paise"] > max_order_paise:
                raise ValueError("Order total exceeds maximum allowed guest order limit.")

            payment_method = form.cleaned_data["payment_method"]
            max_unpaid = getattr(settings, "MAX_UNPAID_ORDERS_PER_IP", 3)
            unpaid_ok, _ = check_rate_limit(
                "unpaid_orders_ip",
                client_ip or "anon",
                limit=max_unpaid,
                window_seconds=unpaid_mins * 60,
            )
            if not unpaid_ok:
                log_security_event(
                    "checkout_unpaid_limit_reached",
                    severity=SecurityEvent.Severity.WARNING,
                    request=request,
                    details={"payment_method": payment_method},
                )
                raise ValueError("Too many unpaid orders from this network. Please complete or wait for existing orders to expire.")

            if payment_method == Order.PaymentMethod.PAY_AT_CAFE:
                pay_cafe_ok, _ = check_rate_limit(
                    "pay_at_cafe",
                    f"{client_ip}:{form.cleaned_data['customer_contact']}",
                    limit=3,
                    window_seconds=3600,
                )
                if not pay_cafe_ok:
                    raise ValueError("Pay at Café order limit reached. Please use online payment.")

            # Require explicit staff confirmation for PAY_AT_CAFE orders before fulfilling
            initial_status = Order.Status.PENDING_PAYMENT

            try:
                totals = calculate_order_totals(
                    fresh_cart["subtotal_paise"],
                    form.cleaned_data.get("coupon_code", ""),
                )
            except CouponError as exc:
                raise ValueError(str(exc))

            order = Order.objects.create(
                order_code=_generate_order_code(),
                tracking_token_hash=token_digest,
                tracking_expires_at=timezone.now() + timedelta(hours=ttl_hours),
                expires_at=(timezone.now() + timedelta(minutes=unpaid_mins))
                if initial_status == Order.Status.PENDING_PAYMENT
                else None,
                idempotency_key=submitted_idem,
                customer_name=form.cleaned_data["customer_name"].strip(),
                customer_contact=form.cleaned_data["customer_contact"].strip(),
                order_type=form.cleaned_data["order_type"],
                payment_method=payment_method,
                special_instructions=form.cleaned_data["special_instructions"].strip(),
                status=initial_status,
                coupon_code=totals["coupon_code"],
                discount_paise=totals["discount_paise"],
                subtotal_paise=fresh_cart["subtotal_paise"],
                tax_paise=totals["tax_paise"],
                total_paise=totals["total_paise"],
            )

            for line in fresh_cart["lines"]:
                OrderItem.objects.create(
                    order=order,
                    menu_item=line["item"],
                    item_name=line["item_name"],
                    unit_price_paise=line["unit_paise"],
                    quantity=line["quantity"],
                    customizations=line["option_labels"],
                    line_total_paise=line["line_total_paise"],
                )
    except RateLimitBackendError:
        return HttpResponse("Security rate-limiting service unavailable.", status=503)
    except IntegrityError:
        # Handle concurrent double-submit cleanly without exposing raw DB constraint details
        log_security_event(
            "checkout_idempotency_conflict",
            severity=SecurityEvent.Severity.WARNING,
            request=request,
        )
        existing = Order.objects.filter(idempotency_key=submitted_idem).first()
        if existing and secrets.compare_digest(submitted_idem, session_idem) and _is_consistent_order(existing, form.cleaned_data):
            return _resume_session_order(request, existing, "")
        messages.error(request, "We could not process your order right now. Please review your bag and try again.")
        return render(request, "orders/checkout.html", {"form": form, "cart": cart}, status=409)
    except ValueError as exc:
        messages.error(request, str(exc))
        return render(request, "orders/checkout.html", {"form": form, "cart": cart}, status=400)

    # Record session ownership, consume active idempotency key, and clear cart
    _store_session_order(request, submitted_idem, order, raw_token)
    request.session.pop(CHECKOUT_IDEM_SESSION_KEY, None)
    clear_cart(request)

    return _resume_session_order(request, order, raw_token)


def _get_order_by_token(token: str) -> Order:
    if not token or len(token) > 128:
        raise Http404("Order not found.")

    digest = hash_token(token)
    order = (
        Order.objects.select_related("payment")
        .filter(tracking_token_hash=digest, tracking_expires_at__gt=timezone.now())
        .prefetch_related("items")
        .first()
    )
    if not order:
        raise Http404("Order not found or tracking link expired.")
    return order


def _is_test_mode_payment(payment) -> bool:
    if not payment or payment.payment_method != "RAZORPAY":
        return False
    # Show test/non-live watermark for TEST and UNKNOWN historical payments; only LIVE hides it
    return getattr(payment, "payment_mode", "UNKNOWN") != "LIVE"


@require_GET
def order_track_view(request, token: str):
    order = _get_order_by_token(token)
    payment = getattr(order, "payment", None)
    return render(
        request,
        "orders/order_track.html",
        {
            "order": order,
            "payment": payment,
            "is_paid": order.is_paid(),
            "is_test_mode_payment": _is_test_mode_payment(payment),
            "tracking_token": token,
        },
    )


@require_GET
def order_paid_receipt_view(request, token: str):
    """Backend-enforced paid receipt endpoint. Never serves a paid receipt for unpaid/cancelled/expired orders."""
    order = _get_order_by_token(token)
    if not order.is_paid():
        log_security_event(
            "unpaid_receipt_access_blocked",
            severity=SecurityEvent.Severity.WARNING,
            request=request,
            details={"order_code": order.order_code, "order_status": order.status},
        )
        return HttpResponse(
            "Payment verification required. Paid receipt is unavailable for unpaid, cancelled, or expired orders.",
            status=403,
        )

    payment = getattr(order, "payment", None)
    return render(
        request,
        "orders/paid_receipt.html",
        {
            "order": order,
            "payment": payment,
            "is_test_mode_payment": _is_test_mode_payment(payment),
            "tracking_token": token,
        },
    )
