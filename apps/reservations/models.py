"""Concurrency-safe table and reservation models with conditional unique constraints and separate tokens."""

from django.db import models


class CafeTable(models.Model):
    class SeatingZone(models.TextChoices):
        INDOOR = "INDOOR", "Indoor Main"
        WINDOW = "WINDOW", "Window Booth"
        LOUNGE = "LOUNGE", "Quiet Lounge"
        PATIO = "PATIO", "36 Mall Atrium Patio"

    table_number = models.CharField(max_length=16, unique=True)
    capacity = models.PositiveIntegerField()
    seating_zone = models.CharField(max_length=16, choices=SeatingZone.choices, default=SeatingZone.INDOOR)
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["capacity", "table_number"]
        constraints = [
            models.CheckConstraint(condition=models.Q(capacity__gte=1), name="cafetable_capacity_gte_1"),
        ]

    def __str__(self) -> str:
        return f"Table {self.table_number} ({self.capacity} guests, {self.get_seating_zone_display()})"


class Reservation(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending Confirmation"
        CONFIRMED = "CONFIRMED", "Confirmed"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"
        EXPIRED = "EXPIRED", "Expired"

    ALLOWED_TRANSITIONS = {
        Status.PENDING: {Status.CONFIRMED, Status.CANCELLED, Status.EXPIRED},
        Status.CONFIRMED: {Status.COMPLETED, Status.CANCELLED},
        Status.COMPLETED: set(),
        Status.CANCELLED: set(),
        Status.EXPIRED: set(),
    }

    reservation_code = models.CharField(max_length=24, unique=True, db_index=True)
    view_token_hash = models.CharField(max_length=64, unique=True, null=True, blank=True, db_index=True)
    cancel_token_hash = models.CharField(max_length=64, unique=True, null=True, blank=True, db_index=True)
    token_expires_at = models.DateTimeField(null=True, blank=True)
    cancel_token_used = models.BooleanField(default=False)

    table = models.ForeignKey(CafeTable, on_delete=models.PROTECT, related_name="reservations")

    reservation_date = models.DateField(db_index=True)
    time_slot = models.TimeField(db_index=True)
    guest_count = models.PositiveIntegerField()
    seating_preference = models.CharField(max_length=16, blank=True)

    customer_name = models.CharField(max_length=100)
    customer_contact = models.CharField(max_length=120)
    contact_verified = models.BooleanField(default=False)
    notes = models.CharField(max_length=250, blank=True)

    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-reservation_date", "time_slot"]
        constraints = [
            models.CheckConstraint(condition=models.Q(guest_count__gte=1), name="reservation_guest_count_gte_1"),
            models.UniqueConstraint(
                fields=["table", "reservation_date", "time_slot"],
                condition=models.Q(status__in=["PENDING", "CONFIRMED"]),
                name="unique_active_table_slot",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.reservation_code} — {self.reservation_date} {self.time_slot} ({self.status})"

    def can_transition_to(self, new_status: str) -> bool:
        return new_status in self.ALLOWED_TRANSITIONS.get(self.status, set())

    def transition_to(self, new_status: str) -> None:
        if not self.can_transition_to(new_status):
            raise ValueError(f"Invalid reservation transition from {self.status} to {new_status}.")
        self.status = new_status
        self.save(update_fields=["status", "updated_at"])


class ReservationOTP(models.Model):
    """Single-use, attempt-limited OTP for contact verification on reservations."""

    contact_hash = models.CharField(max_length=64, db_index=True)
    otp_hash = models.CharField(max_length=64)
    attempts = models.PositiveIntegerField(default=0)
    is_used = models.BooleanField(default=False)
    expires_at = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
