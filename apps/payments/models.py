"""Payment and processed webhook event models with strict state machine."""

from decimal import Decimal

from django.conf import settings
from django.db import models

from apps.orders.models import Order


class Payment(models.Model):
    class Method(models.TextChoices):
        RAZORPAY = "RAZORPAY", "Razorpay Online"
        CASH = "CASH", "Cash at Café"
        UPI_COUNTER = "UPI_COUNTER", "UPI at Café Counter"
        CARD_COUNTER = "CARD_COUNTER", "Card at Café Counter"

    class Mode(models.TextChoices):
        TEST = "TEST", "Test Mode"
        LIVE = "LIVE", "Live Mode"
        UNKNOWN = "UNKNOWN", "Unknown Mode"

    class Status(models.TextChoices):
        CREATED = "CREATED", "Created"
        AUTHORIZED = "AUTHORIZED", "Authorized"
        CAPTURED = "CAPTURED", "Captured"
        FAILED = "FAILED", "Failed"
        REFUNDED = "REFUNDED", "Refunded"

    ALLOWED_TRANSITIONS = {
        Status.CREATED: {Status.AUTHORIZED, Status.CAPTURED, Status.FAILED},
        Status.AUTHORIZED: {Status.CAPTURED, Status.FAILED},
        Status.CAPTURED: {Status.REFUNDED},
        # A failed attempt must not block reconciliation of a subsequent legitimate capture.
        Status.FAILED: {Status.AUTHORIZED, Status.CAPTURED},
        Status.REFUNDED: set(),
    }

    order = models.OneToOneField(Order, on_delete=models.PROTECT, related_name="payment")
    payment_method = models.CharField(max_length=16, choices=Method.choices, default=Method.RAZORPAY)
    payment_mode = models.CharField(max_length=16, choices=Mode.choices, default=Mode.UNKNOWN, db_index=True)
    razorpay_order_id = models.CharField(max_length=64, unique=True)
    razorpay_payment_id = models.CharField(max_length=64, unique=True, null=True, blank=True)
    amount_paise = models.PositiveIntegerField()
    currency = models.CharField(max_length=8, default="INR")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.CREATED, db_index=True)
    last_webhook_event_id = models.CharField(max_length=80, blank=True)
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recorded_payments",
    )
    received_at = models.DateTimeField(null=True, blank=True)
    reconciliation_required = models.BooleanField(default=False, db_index=True)
    reconciliation_note = models.CharField(max_length=255, blank=True)
    refund_id = models.CharField(max_length=64, unique=True, null=True, blank=True)
    refunded_at = models.DateTimeField(null=True, blank=True)
    refunded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="processed_refunds",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(amount_paise__gte=100), name="payment_amount_gte_100"),
        ]

    def __str__(self) -> str:
        return f"Payment {self.razorpay_order_id} [{self.status}]"

    @property
    def amount_rupees(self) -> Decimal:
        return (Decimal(self.amount_paise) / Decimal("100")).quantize(Decimal("0.01"))

    def transition_to(self, new_status: str) -> None:
        if new_status == self.status:
            return
        if new_status not in self.ALLOWED_TRANSITIONS.get(self.status, set()):
            raise ValueError(f"Invalid payment transition from {self.status} to {new_status}.")
        self.status = new_status
        self.save(update_fields=["status", "updated_at"])


class PaymentAttempt(models.Model):
    """Immutable-history ledger of every Razorpay order attempt for delayed capture reconciliation."""

    payment = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name="attempts")
    razorpay_order_id = models.CharField(max_length=64, unique=True, db_index=True)
    razorpay_payment_id = models.CharField(max_length=64, unique=True, null=True, blank=True)
    amount_paise = models.PositiveIntegerField()
    currency = models.CharField(max_length=8, default="INR")
    status = models.CharField(max_length=16, choices=Payment.Status.choices, default=Payment.Status.CREATED, db_index=True)
    payment_mode = models.CharField(max_length=16, choices=Payment.Mode.choices, default=Payment.Mode.UNKNOWN)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Attempt {self.razorpay_order_id} [{self.status}]"


class ProcessedWebhookEvent(models.Model):
    """Stores unique webhook event IDs to guarantee replay protection and idempotency."""

    event_id = models.CharField(max_length=128, unique=True, db_index=True)
    event_type = models.CharField(max_length=64)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_at"]

    def __str__(self) -> str:
        return f"{self.event_type}:{self.event_id}"
