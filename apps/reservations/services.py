"""Concurrency-safe reservation allocation, hold expiry, and state-transition enforcement."""

from datetime import date, datetime, time, timedelta
import hashlib
import secrets

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.utils import timezone

from apps.security.services import generate_scoped_token, normalize_and_validate_contact

from .models import CafeTable, Reservation


class ReservationError(Exception):
    """Base reservation validation or allocation error."""


class NoTableAvailableError(ReservationError):
    """Raised when no matching table is free in the requested slot."""


def get_valid_time_slots() -> list[time]:
    open_hour = settings.CAFE_CONFIG.get("open_hour", 9)
    close_hour = settings.CAFE_CONFIG.get("close_hour", 23)
    return [time(hour=h, minute=0) for h in range(open_hour, close_hour)]


def expire_stale_holds(now=None) -> int:
    """Expire abandoned PENDING holds so they do not permanently consume table inventory."""
    now = now or timezone.now()
    return Reservation.objects.filter(
        status=Reservation.Status.PENDING,
        expires_at__isnull=False,
        expires_at__lte=now,
    ).update(status=Reservation.Status.EXPIRED, updated_at=now)


def validate_reservation_window(res_date: date, slot: time, guest_count: int) -> None:
    now_local = timezone.localtime(timezone.now())
    today = now_local.date()
    max_days = getattr(settings, "RESERVATION_MAX_ADVANCE_DAYS", 30)
    max_guests = getattr(settings, "RESERVATION_MAX_PARTY_SIZE", 10)

    if res_date < today:
        raise ReservationError("Reservation date cannot be in the past.")
    if res_date > today + timedelta(days=max_days):
        raise ReservationError(f"Reservations can only be made up to {max_days} days in advance.")
    if guest_count < 1 or guest_count > max_guests:
        raise ReservationError(f"Guest count must be between 1 and {max_guests}.")

    valid_slots = get_valid_time_slots()
    if slot not in valid_slots:
        raise ReservationError("Selected time slot is outside café opening hours.")

    if res_date == today:
        slot_dt = timezone.make_aware(datetime.combine(res_date, slot), now_local.tzinfo)
        if slot_dt <= now_local + timedelta(minutes=15):
            raise ReservationError("Please choose a time slot at least 15 minutes from now.")


def get_available_slots(res_date: date, guest_count: int, seating_zone: str = "") -> list[dict]:
    """Read-only slot availability query (does NOT mutate DB on GET)."""
    now = timezone.now()
    now_local = timezone.localtime(now)
    today = now_local.date()
    max_days = getattr(settings, "RESERVATION_MAX_ADVANCE_DAYS", 30)

    if res_date < today or res_date > today + timedelta(days=max_days):
        return []

    tables_qs = CafeTable.objects.filter(is_active=True, capacity__gte=guest_count)
    if seating_zone:
        tables_qs = tables_qs.filter(seating_zone=seating_zone)
    total_matching_tables = tables_qs.count()

    results = []
    for slot in get_valid_time_slots():
        if res_date == today:
            slot_dt = timezone.make_aware(datetime.combine(res_date, slot), now_local.tzinfo)
            if slot_dt <= now_local + timedelta(minutes=15):
                continue

        booked_table_ids = set(
            Reservation.objects.filter(
                reservation_date=res_date,
                time_slot=slot,
                table__in=tables_qs,
            )
            .filter(
                Q(status=Reservation.Status.CONFIRMED)
                | Q(status=Reservation.Status.PENDING, expires_at__gt=now)
                | Q(status=Reservation.Status.PENDING, expires_at__isnull=True)
            )
            .values_list("table_id", flat=True)
        )
        available_count = max(0, total_matching_tables - len(booked_table_ids))
        results.append(
            {
                "value": slot.strftime("%H:%M"),
                "label": slot.strftime("%I:%M %p"),
                "available": available_count > 0,
                "remaining_tables": available_count,
            }
        )
    return results


def create_reservation(
    *,
    res_date: date,
    slot: time,
    guest_count: int,
    customer_name: str,
    customer_contact: str,
    seating_preference: str = "",
    notes: str = "",
    contact_verified: bool = False,
) -> tuple[Reservation, str, str]:
    """
    Atomically allocate a table using consistent lock ordering + conditional DB unique constraint.
    Returns (Reservation, raw_view_token, raw_cancel_token).
    """
    validate_reservation_window(res_date, slot, guest_count)
    normalized_contact = normalize_and_validate_contact(customer_contact)

    hold_minutes = getattr(settings, "RESERVATION_HOLD_MINUTES", 15)
    daily_quota = getattr(settings, "RESERVATION_DAILY_CONTACT_QUOTA", 3)
    raw_view_token, view_digest = generate_scoped_token()
    raw_cancel_token, cancel_digest = generate_scoped_token()

    token_exp = timezone.make_aware(
        datetime.combine(res_date + timedelta(days=1), time(23, 59)),
        timezone.get_current_timezone(),
    )

    try:
        with transaction.atomic():
            if connection.vendor == "postgresql":
                lock_digest = hashlib.sha256(f"res_quota:{res_date.isoformat()}:{normalized_contact}".encode("utf-8")).digest()
                lock_key = int.from_bytes(lock_digest[:8], byteorder="big", signed=True)
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_xact_lock(%s)", [lock_key])

            now = timezone.now()
            expire_stale_holds(now=now)

            duplicate_exists = (
                Reservation.objects.filter(
                    reservation_date=res_date,
                    time_slot=slot,
                    customer_contact=normalized_contact,
                )
                .filter(
                    Q(status=Reservation.Status.CONFIRMED)
                    | Q(status=Reservation.Status.PENDING, expires_at__gt=now)
                )
                .exists()
            )
            if duplicate_exists:
                raise ReservationError("You already have an active reservation for this time slot.")

            active_day_count = (
                Reservation.objects.filter(
                    reservation_date=res_date,
                    customer_contact=normalized_contact,
                )
                .filter(
                    Q(status=Reservation.Status.CONFIRMED)
                    | Q(status=Reservation.Status.PENDING, expires_at__gt=now)
                )
                .count()
            )
            if active_day_count >= daily_quota:
                raise ReservationError("Daily reservation limit reached for this contact.")

            # Consistent lock order by table PK
            locked_tables = list(
                CafeTable.objects.select_for_update()
                .filter(is_active=True, capacity__gte=guest_count)
                .order_by("id")
            )
            if not locked_tables:
                raise NoTableAvailableError("No tables match the requested party size.")

            # Sort in-memory for optimal capacity & zone preference after deterministic PK lock
            locked_tables.sort(
                key=lambda t: (
                    0 if (seating_preference and t.seating_zone == seating_preference) else 1,
                    t.capacity,
                    t.table_number,
                )
            )

            booked_table_ids = set(
                Reservation.objects.select_for_update()
                .filter(
                    reservation_date=res_date,
                    time_slot=slot,
                    table_id__in=[t.id for t in locked_tables],
                )
                .filter(
                    Q(status=Reservation.Status.CONFIRMED)
                    | Q(status=Reservation.Status.PENDING, expires_at__gt=now)
                    | Q(status=Reservation.Status.PENDING, expires_at__isnull=True)
                )
                .values_list("table_id", flat=True)
            )

            chosen_table = next((t for t in locked_tables if t.id not in booked_table_ids), None)
            if not chosen_table:
                raise NoTableAvailableError("All suitable tables are booked for this time slot.")

            reservation = Reservation.objects.create(
                reservation_code=f"RES-{res_date:%Y%m%d}-{secrets.token_hex(3).upper()}",
                view_token_hash=view_digest,
                cancel_token_hash=cancel_digest,
                token_expires_at=token_exp,
                table=chosen_table,
                reservation_date=res_date,
                time_slot=slot,
                guest_count=guest_count,
                seating_preference=seating_preference,
                customer_name=customer_name.strip(),
                customer_contact=normalized_contact,
                contact_verified=contact_verified,
                notes=notes.strip(),
                status=Reservation.Status.PENDING,
                expires_at=now + timedelta(minutes=hold_minutes),
            )
    except IntegrityError as exc:
        raise NoTableAvailableError("Table was just booked by another guest. Please select another slot.") from exc

    return reservation, raw_view_token, raw_cancel_token


def staff_transition_reservation(reservation_code: str, new_status: str) -> Reservation:
    """Lock reservation row and prevent confirming expired PENDING holds without reallocation."""
    expired_detected = False
    with transaction.atomic():
        now = timezone.now()
        reservation = Reservation.objects.select_for_update().get(reservation_code=reservation_code)

        if (
            reservation.status == Reservation.Status.PENDING
            and reservation.expires_at
            and reservation.expires_at <= now
        ):
            reservation.transition_to(Reservation.Status.EXPIRED)
            expired_detected = True
        else:
            reservation.transition_to(new_status)
            if new_status == Reservation.Status.CONFIRMED and reservation.expires_at:
                reservation.expires_at = None
                reservation.save(update_fields=["expires_at", "updated_at"])

    if expired_detected:
        raise ReservationError("This pending hold has expired and cannot be confirmed without rebooking.")
    return reservation
