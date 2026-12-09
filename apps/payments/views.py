"""Payment callback verification (signature + gateway API fetch) and raw-body Razorpay webhook."""

import json

from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.security.models import SecurityEvent
from apps.security.services import RateLimitBackendError, check_rate_limit, get_client_ip, log_security_event

from .services import (
    PaymentConfigError,
    PaymentVerificationError,
    process_failed_payment,
    process_verified_payment,
    verify_and_capture_callback,
    verify_webhook_signature,
)


@require_POST
def payment_verify_view(request):
    """Verify Razorpay checkout callback signature AND gateway capture state before confirming order."""
    client_ip = get_client_ip(request)
    try:
        allowed, _ = check_rate_limit("payment_verify", client_ip or "anon", limit=20, window_seconds=300)
    except RateLimitBackendError:
        return JsonResponse({"error": "Rate-limiting service unavailable."}, status=503)
    if not allowed:
        return JsonResponse({"error": "Rate limit exceeded."}, status=429)

    rp_order_id = (request.POST.get("razorpay_order_id") or "").strip()[:64]
    rp_payment_id = (request.POST.get("razorpay_payment_id") or "").strip()[:64]
    rp_signature = (request.POST.get("razorpay_signature") or "").strip()[:128]

    try:
        payment = verify_and_capture_callback(
            razorpay_order_id=rp_order_id,
            razorpay_payment_id=rp_payment_id,
            razorpay_signature=rp_signature,
            request=request,
        )
    except PaymentConfigError:
        return JsonResponse({"error": "Payment service unavailable."}, status=503)
    except (PaymentVerificationError, ValueError) as exc:
        log_security_event(
            "payment_verification_rejected",
            severity=SecurityEvent.Severity.HIGH,
            request=request,
            details={"razorpay_order_id": rp_order_id, "reason": str(exc)},
        )
        return JsonResponse({"error": "Payment verification failed."}, status=400)

    if payment.reconciliation_required or payment.order.status in (
        payment.order.Status.CANCELLED,
        payment.order.Status.EXPIRED,
    ):
        return JsonResponse(
            {"error": "Order is no longer active; payment recorded for refund/reconciliation."},
            status=409,
        )

    return JsonResponse({"status": "verified", "order_code": payment.order.order_code})


@csrf_exempt
@require_POST
def payment_webhook_view(request):
    """
    Dedicated Razorpay webhook endpoint.
    CSRF-exempt ONLY because it enforces strict HMAC-SHA256 signature verification on the raw request body.
    """
    if len(request.body) > 512 * 1024:
        return HttpResponse("Payload too large", status=413)

    client_ip = get_client_ip(request)
    try:
        allowed, _ = check_rate_limit("payment_webhook", client_ip or "webhook", limit=120, window_seconds=60)
        if not allowed:
            return HttpResponse("Rate limit exceeded", status=429)
    except RateLimitBackendError:
        return HttpResponse("Rate-limiting service unavailable", status=503)

    signature = request.META.get("HTTP_X_RAZORPAY_SIGNATURE", "")
    raw_body = request.body

    if not verify_webhook_signature(raw_body, signature):
        log_security_event(
            "invalid_webhook_signature",
            severity=SecurityEvent.Severity.HIGH,
            request=request,
        )
        return HttpResponse("Invalid signature", status=400)

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return HttpResponse("Malformed JSON", status=400)

    event = payload.get("event", "")
    event_id = (request.META.get("HTTP_X_RAZORPAY_EVENT_ID") or "").strip()[:128]
    if not event_id:
        event_id = f"{event}:{payload.get('created_at', '')}:{payload.get('payload', {}).get('payment', {}).get('entity', {}).get('id', '')}"[:128]

    entity = payload.get("payload", {}).get("payment", {}).get("entity", {})
    rp_order_id = entity.get("order_id", "")
    rp_payment_id = entity.get("id", "")
    amount_paise = entity.get("amount")
    currency = entity.get("currency", "INR")
    entity_status = entity.get("status", "")

    if event == "payment.captured" and rp_order_id and rp_payment_id and entity_status == "captured":
        try:
            process_verified_payment(
                razorpay_order_id=rp_order_id,
                razorpay_payment_id=rp_payment_id,
                amount_paise=amount_paise,
                currency=currency,
                event_id=event_id,
                request=request,
            )
        except (PaymentVerificationError, ValueError) as exc:
            log_security_event(
                "webhook_verification_error",
                severity=SecurityEvent.Severity.HIGH,
                request=request,
                details={"reason": str(exc)},
            )
            return HttpResponse("Verification failed", status=400)
    elif event == "payment.failed" and rp_order_id:
        process_failed_payment(razorpay_order_id=rp_order_id, event_id=event_id, request=request)

    return JsonResponse({"status": "ok"})
