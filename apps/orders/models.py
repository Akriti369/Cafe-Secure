"""Guest order and order item models with payment-dependent state machine."""

from decimal import Decimal

from django.db import models

from apps.menu.models import MenuItem


class Order(models.Model):
    class OrderType(models.TextChoices):
        PICKUP = "PICKUP", "Café Pickup"
        DINE_IN = "DINE_IN", "Dine-In"

    class PaymentMethod(models.TextChoices):
        ONLINE = "ONLINE", "Online Payment (Razorpay)"
        PAY_AT_CAFE = "PAY_AT_CAFE", "Pay at Café"

    class Status(models.TextChoices):
        PENDING_PAYMENT = "PENDING_PAYMENT", "Pending Payment"
        CONFIRMED = "CONFIRMED", "Confirmed"
        PREPARING = "PREPARING", "Preparing"
        READY = "READY", "Ready for Pickup"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"
        EXPIRED = "EXPIRED", "Expired"

    ALLOWED_TRANSITIONS = {
        Status.PENDING_PAYMENT: {Status.CONFIRMED, Status.CANCELLED, Status.EXPIRED},
        Status.CONFIRMED: {Status.PREPARING, Status.CANCELLED},
        Status.PREPARING: {Status.READY, Status.CANCELLED},
        Status.READY: {Status.COMPLETED},
        Status.COMPLETED: set(),
        Status.CANCELLED: set(),
        Status.EXPIRED: set(),
    }

    order_code = models.CharField(max_length=24, unique=True, db_index=True)
    tracking_token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    tracking_expires_at = models.DateTimeField()
    idempotency_key = models.CharField(max_length=64, unique=True, null=True, blank=True)

    customer_name = models.CharField(max_length=100)
    customer_contact = models.CharField(max_length=120)
    order_type = models.CharField(max_length=16, choices=OrderType.choices, default=OrderType.PICKUP)
    payment_method = models.CharField(max_length=16, choices=PaymentMethod.choices, default=PaymentMethod.ONLINE)
    special_instructions = models.CharField(max_length=250, blank=True)

    status = models.CharField(max_length=24, choices=Status.choices, default=Status.PENDING_PAYMENT, db_index=True)
    coupon_code = models.CharField(max_length=24, blank=True, default="")
    discount_paise = models.PositiveIntegerField(default=0)
    subtotal_paise = models.PositiveIntegerField()
    tax_paise = models.PositiveIntegerField()
    total_paise = models.PositiveIntegerField()
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(subtotal_paise__gte=100), name="order_subtotal_gte_100"),
            models.CheckConstraint(condition=models.Q(total_paise__gte=100), name="order_total_gte_100"),
        ]

    def __str__(self) -> str:
        return f"{self.order_code} ({self.status})"

    @property
    def subtotal_rupees(self) -> Decimal:
        return (Decimal(self.subtotal_paise) / Decimal("100")).quantize(Decimal("0.01"))

    @property
    def discount_rupees(self) -> Decimal:
        return (Decimal(self.discount_paise) / Decimal("100")).quantize(Decimal("0.01"))

    @property
    def tax_rupees(self) -> Decimal:
        return (Decimal(self.tax_paise) / Decimal("100")).quantize(Decimal("0.01"))

    @property
    def total_rupees(self) -> Decimal:
        return (Decimal(self.total_paise) / Decimal("100")).quantize(Decimal("0.01"))

    def has_captured_payment(self) -> bool:
        payment = getattr(self, "payment", None)
        return bool(
            payment
            and payment.status == "CAPTURED"
            and payment.amount_paise == self.total_paise
        )

    def is_paid(self) -> bool:
        """True only when the order is active and backed by a captured full-amount Payment record."""
        if self.status in (self.Status.PENDING_PAYMENT, self.Status.CANCELLED, self.Status.EXPIRED):
            return False
        return self.has_captured_payment()

    def can_transition_to(self, new_status: str) -> bool:
        if new_status not in self.ALLOWED_TRANSITIONS.get(self.status, set()):
            return False
        # Online orders CANNOT advance to CONFIRMED/PREPARING/READY/COMPLETED without captured payment
        if self.payment_method == self.PaymentMethod.ONLINE and new_status in (
            self.Status.CONFIRMED,
            self.Status.PREPARING,
            self.Status.READY,
            self.Status.COMPLETED,
        ):
            return self.has_captured_payment()
        # Pay-at-Café orders require an explicit recorded payment before marking COMPLETED
        if self.payment_method == self.PaymentMethod.PAY_AT_CAFE and new_status == self.Status.COMPLETED:
            return self.has_captured_payment()
        return True

    def transition_to(self, new_status: str) -> None:
        if not self.can_transition_to(new_status):
            raise ValueError(f"Invalid or unpaid order transition from {self.status} to {new_status}.")
        self.status = new_status
        self.save(update_fields=["status", "updated_at"])


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    menu_item = models.ForeignKey(MenuItem, on_delete=models.SET_NULL, null=True, blank=True)
    item_name = models.CharField(max_length=120)
    unit_price_paise = models.PositiveIntegerField()
    quantity = models.PositiveIntegerField()
    customizations = models.JSONField(default=list, blank=True)
    line_total_paise = models.PositiveIntegerField()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gte=1, quantity__lte=20), name="orderitem_qty_1_to_20"),
            models.CheckConstraint(condition=models.Q(unit_price_paise__gte=100), name="orderitem_unit_price_gte_100"),
            models.CheckConstraint(condition=models.Q(line_total_paise__gte=100), name="orderitem_line_total_gte_100"),
        ]

    def __str__(self) -> str:
        return f"{self.quantity}x {self.item_name}"

    @property
    def unit_price_rupees(self) -> Decimal:
        return (Decimal(self.unit_price_paise) / Decimal("100")).quantize(Decimal("0.01"))

    @property
    def line_total_rupees(self) -> Decimal:
        return (Decimal(self.line_total_paise) / Decimal("100")).quantize(Decimal("0.01"))
