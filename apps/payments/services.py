"""Server-side Razorpay integration: signature + gateway API capture verification + refunds."""

import hashlib
import hmac

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.orders.models import Order
from apps.security.models import SecurityEvent
from apps.security.resilience import CircuitOpenError, razorpay_circuit, retry_with_backoff
from apps.security.services import log_audit_event, log_security_event

from .models import Payment, ProcessedWebhookEvent


class PaymentConfigError(Exception):
    """Raised when Razorpay credentials are not configured."""


class PaymentVerificationError(Exception):
    """Raised when payment signature, gateway status, amount, or ownership verification fails."""


def get_razorpay_client():
    import razorpay

    key_id = getattr(settings, "RAZORPAY_KEY_ID", "")
    key_secret = getattr(settings, "RAZORPAY_KEY_SECRET", "")
    if not key_id or not key_secret or "replace_with" in key_id:
        raise PaymentConfigError("Razorpay test-mode credentials are not configured.")
    return razorpay.Client(auth=(key_id, key_secret))


def _current_razorpay_mode() -> str:
    key_id = getattr(settings, "RAZORPAY_KEY_ID", "")
    if key_id.startswith("rzp_live_"):
        return Payment.Mode.LIVE
    if key_id.startswith("rzp_test_"):
        return Payment.Mode.TEST
    return Payment.Mode.UNKNOWN


def create_razorpay_order(order: Order) -> Payment:
    """Create or safely reuse a Razorpay order using server-computed integer paise."""
    existing = Payment.objects.filter(order=order).first()
    if existing is not None:
        if existing.status == Payment.Status.CAPTURED:
            raise PaymentVerificationError("Payment has already been captured for this order.")
        if existing.status in (Payment.Status.CREATED, Payment.Status.AUTHORIZED) and existing.amount_paise == order.total_paise:
            return existing

    client = get_razorpay_client()
    try:
        rp_order = razorpay_circuit.call(
            lambda: retry_with_backoff(
                lambda: client.order.create(
                    {
                        "amount": order.total_paise,
                        "currency": "INR",
                        "receipt": order.order_code,
                        "payment_capture": 1,
                    }
                ),
                retries=2,
                base_delay=0.2,
            )
        )
    except (CircuitOpenError, Exception) as exc:
        raise PaymentConfigError(f"Razorpay order creation failed: {exc}") from exc

    try:
        with transaction.atomic():
            return Payment.objects.create(
                order=order,
                payment_method=Payment.Method.RAZORPAY,
                payment_mode=_current_razorpay_mode(),
                razorpay_order_id=rp_order["id"],
                amount_paise=order.total_paise,
                currency="INR",
                status=Payment.Status.CREATED,
            )
    except IntegrityError:
        concurrent = Payment.objects.filter(order=order).first()
        if concurrent is not None:
            if concurrent.status == Payment.Status.CAPTURED:
                raise PaymentVerificationError("Payment has already been captured for this order.")
            return concurrent
        raise PaymentConfigError("Unable to initialize payment record.")


def verify_payment_signature(razorpay_order_id: str, razorpay_payment_id: str, razorpay_signature: str) -> bool:
    """Constant-time HMAC-SHA256 verification for Razorpay checkout callback."""
    secret = getattr(settings, "RAZORPAY_KEY_SECRET", "")
    if not secret or not razorpay_order_id or not razorpay_payment_id or not razorpay_signature:
        return False

    payload = f"{razorpay_order_id}|{razorpay_payment_id}".encode("utf-8")
    expected = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, razorpay_signature)


def verify_webhook_signature(raw_body: bytes, signature: str) -> bool:
    """Constant-time HMAC-SHA256 verification against raw webhook request body."""
    secret = getattr(settings, "RAZORPAY_WEBHOOK_SECRET", "")
    if not secret or not raw_body or not signature:
        return False

    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def fetch_gateway_payment(razorpay_payment_id: str) -> dict:
    """Fetch authoritative payment state directly from Razorpay API (outside DB locks)."""
    client = get_razorpay_client()
    try:
        return razorpay_circuit.call(
            lambda: retry_with_backoff(lambda: client.payment.fetch(razorpay_payment_id), retries=2, base_delay=0.2)
        )
    except Exception as exc:
        raise PaymentVerificationError(f"Unable to verify payment with Razorpay API: {exc}") from exc


def verify_and_capture_callback(
    razorpay_order_id: str,
    razorpay_payment_id: str,
    razorpay_signature: str,
    request=None,
) -> Payment:
    """
    Full 11-step payment verification:
    1. Verify HMAC-SHA256 signature.
    2. Fetch actual payment from Razorpay API.
    3. Require status == 'captured' (reject 'authorized' / uncaptured).
    4. Verify order_id, amount, currency, and non-reuse atomically.
    """
    if not verify_payment_signature(razorpay_order_id, razorpay_payment_id, razorpay_signature):
        raise PaymentVerificationError("Invalid payment signature.")

    rp_payment = fetch_gateway_payment(razorpay_payment_id)
    if rp_payment.get("status") != "captured":
        raise PaymentVerificationError("Payment is not captured at the gateway.")
    if rp_payment.get("order_id") != razorpay_order_id:
        raise PaymentVerificationError("Gateway payment does not belong to this Razorpay order.")

    return process_verified_payment(
        razorpay_order_id=razorpay_order_id,
        razorpay_payment_id=razorpay_payment_id,
        amount_paise=rp_payment.get("amount"),
        currency=rp_payment.get("currency", "INR"),
        request=request,
    )


def process_verified_payment(
    razorpay_order_id: str,
    razorpay_payment_id: str,
    amount_paise: int | None = None,
    currency: str = "INR",
    event_id: str = "",
    request=None,
) -> Payment:
    """Atomically verify ownership, amount, and idempotency, then mark Payment CAPTURED and Order CONFIRMED."""
    with transaction.atomic():
        if event_id:
            try:
                with transaction.atomic():
                    ProcessedWebhookEvent.objects.create(event_id=event_id, event_type="payment.captured")
            except IntegrityError:
                existing = Payment.objects.filter(razorpay_order_id=razorpay_order_id).first()
                if existing:
                    return existing
                raise PaymentVerificationError("Duplicate webhook event.")

        payment = Payment.objects.select_for_update().filter(razorpay_order_id=razorpay_order_id).first()
        if not payment:
            raise PaymentVerificationError("Unknown payment order reference.")

        order = Order.objects.select_for_update().get(pk=payment.order_id)

        if payment.status == Payment.Status.CAPTURED:
            if payment.razorpay_payment_id and payment.razorpay_payment_id != razorpay_payment_id:
                raise PaymentVerificationError("Conflicting payment ID for already captured order.")
            return payment

        duplicate = (
            Payment.objects.filter(razorpay_payment_id=razorpay_payment_id)
            .exclude(pk=payment.pk)
            .exists()
        )
        if duplicate:
            raise PaymentVerificationError("Payment ID is already associated with another order.")

        if amount_paise is None or int(amount_paise) != payment.amount_paise:
            raise PaymentVerificationError("Captured amount does not match order total.")

        if currency != payment.currency:
            raise PaymentVerificationError("Currency mismatch.")

        payment.razorpay_payment_id = razorpay_payment_id
        payment.payment_method = Payment.Method.RAZORPAY
        if payment.payment_mode == Payment.Mode.UNKNOWN:
            payment.payment_mode = _current_razorpay_mode()
        if event_id:
            payment.last_webhook_event_id = event_id

        if order.status in (Order.Status.CANCELLED, Order.Status.EXPIRED):
            payment.reconciliation_required = True
            payment.reconciliation_note = f"Late capture received while order was {order.status}; refund/reconciliation required."
            payment.save(
                update_fields=[
                    "razorpay_payment_id",
                    "payment_method",
                    "payment_mode",
                    "last_webhook_event_id",
                    "reconciliation_required",
                    "reconciliation_note",
                    "updated_at",
                ]
            )
            payment.transition_to(Payment.Status.CAPTURED)
            log_audit_event(
                actor=None,
                action="payment_reconciliation_required",
                target_type="Order",
                target_id=order.order_code,
                after_state={"payment_status": payment.status, "order_status": order.status, "reconciliation_required": True},
                request=request,
            )
            log_security_event(
                "payment_late_capture_reconciliation_required",
                severity=SecurityEvent.Severity.HIGH,
                request=request,
                details={"order_code": order.order_code, "order_status": order.status},
            )
            return payment

        payment.save(update_fields=["razorpay_payment_id", "payment_method", "payment_mode", "last_webhook_event_id", "updated_at"])

        payment.transition_to(Payment.Status.CAPTURED)
        if order.status == Order.Status.PENDING_PAYMENT:
            order.transition_to(Order.Status.CONFIRMED)

        log_audit_event(
            actor=None,
            action="payment_captured",
            target_type="Order",
            target_id=order.order_code,
            after_state={"payment_status": payment.status, "order_status": order.status},
            request=request,
        )
        log_security_event(
            "payment_verified_captured",
            severity=SecurityEvent.Severity.INFO,
            request=request,
            details={"order_code": order.order_code},
        )
        return payment


def process_failed_payment(razorpay_order_id: str, event_id: str = "", request=None) -> None:
    """Handle payment failure webhook safely and idempotently."""
    with transaction.atomic():
        if event_id:
            try:
                with transaction.atomic():
                    ProcessedWebhookEvent.objects.create(event_id=event_id, event_type="payment.failed")
            except IntegrityError:
                return

        payment = Payment.objects.select_for_update().filter(razorpay_order_id=razorpay_order_id).first()
        if not payment:
            return
        if payment.status in (Payment.Status.CAPTURED, Payment.Status.REFUNDED):
            return
        if event_id:
            payment.last_webhook_event_id = event_id
            payment.save(update_fields=["last_webhook_event_id", "updated_at"])
        payment.transition_to(Payment.Status.FAILED)
        log_security_event(
            "payment_failed",
            severity=SecurityEvent.Severity.WARNING,
            request=request,
            details={"razorpay_order_id": razorpay_order_id},
        )


def issue_refund(order: Order, actor, request=None) -> Payment:
    """Authorized, idempotent refund workflow for captured payments."""
    with transaction.atomic():
        payment = Payment.objects.select_for_update().filter(order=order).first()
        if not payment or payment.status != Payment.Status.CAPTURED or not payment.razorpay_payment_id:
            raise PaymentVerificationError("Only captured payments can be refunded.")
        if payment.refund_id:
            raise PaymentVerificationError("Refund already processed for this payment.")

        client = get_razorpay_client()
        rp_refund = client.payment.refund(payment.razorpay_payment_id, {"amount": payment.amount_paise})

        payment.refund_id = rp_refund["id"]
        payment.refunded_at = timezone.now()
        payment.refunded_by = actor
        payment.save(update_fields=["refund_id", "refunded_at", "refunded_by", "updated_at"])
        payment.transition_to(Payment.Status.REFUNDED)

        if order.can_transition_to(Order.Status.CANCELLED):
            order.transition_to(Order.Status.CANCELLED)

        log_audit_event(
            actor=actor,
            action="payment_refunded",
            target_type="Order",
            target_id=order.order_code,
            after_state={"refund_id": payment.refund_id, "payment_status": payment.status},
            request=request,
        )
        return payment


def record_cafe_payment(
    order: Order,
    actor,
    method: str = Payment.Method.CASH,
    request=None,
) -> Payment:
    """Record explicit Pay-at-Café payment collected by authorized staff."""
    allowed_methods = (Payment.Method.CASH, Payment.Method.UPI_COUNTER, Payment.Method.CARD_COUNTER)
    if method not in allowed_methods:
        raise PaymentVerificationError("Invalid Pay-at-Café payment method.")
    if not actor or not getattr(actor, "is_authenticated", False):
        raise PaymentVerificationError("Authenticated staff member required to record payment.")

    now = timezone.now()
    with transaction.atomic():
        locked_order = Order.objects.select_for_update().get(pk=order.pk)
        if locked_order.payment_method != Order.PaymentMethod.PAY_AT_CAFE:
            raise PaymentVerificationError("Counter payment can only be recorded for Pay-at-Café orders.")
        if locked_order.status in (Order.Status.CANCELLED, Order.Status.EXPIRED):
            raise PaymentVerificationError("Cannot record payment for a cancelled or expired order.")

        existing = Payment.objects.select_for_update().filter(order=locked_order).first()
        if existing is not None:
            if existing.status == Payment.Status.CAPTURED:
                raise PaymentVerificationError("Payment has already been recorded for this order.")
            raise PaymentVerificationError("Payment record already exists in a conflicting state.")

        payment = Payment.objects.create(
            order=locked_order,
            payment_method=method,
            razorpay_order_id=f"CAFE-{locked_order.order_code}",
            razorpay_payment_id=f"CAFE-{locked_order.order_code}",
            amount_paise=locked_order.total_paise,
            currency="INR",
            status=Payment.Status.CAPTURED,
            received_by=actor,
            received_at=now,
        )

        log_audit_event(
            actor=actor,
            action="cafe_payment_recorded",
            target_type="Order",
            target_id=locked_order.order_code,
            after_state={
                "payment_status": payment.status,
                "payment_method": payment.payment_method,
                "amount_paise": payment.amount_paise,
                "received_by": getattr(actor, "username", ""),
                "received_at": now.isoformat(),
            },
            request=request,
        )
        log_security_event(
            "cafe_payment_recorded",
            severity=SecurityEvent.Severity.INFO,
            request=request,
            details={
                "order_code": locked_order.order_code,
                "method": method,
                "amount_paise": locked_order.total_paise,
            },
        )
        return payment
