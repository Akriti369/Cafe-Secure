"""Concurrency and hold-expiry tests for table reservations (including multi-connection PostgreSQL test)."""

from concurrent.futures import ThreadPoolExecutor
from datetime import time, timedelta

import pytest
from django.core.management import call_command
from django.db import close_old_connections, connection
from django.utils import timezone

from apps.reservations.models import Reservation
from apps.reservations.services import NoTableAvailableError, create_reservation, expire_stale_holds


@pytest.mark.django_db
def test_cannot_double_book_last_matching_table(db):
    call_command("seed_cafe_data")
    tomorrow = timezone.localtime(timezone.now()).date() + timedelta(days=2)
    slot = time(19, 0)

    res1, _, _ = create_reservation(
        res_date=tomorrow,
        slot=slot,
        guest_count=10,
        customer_name="First Party",
        customer_contact="9111111111",
    )
    assert res1.table.table_number == "T8"

    with pytest.raises(NoTableAvailableError):
        create_reservation(
            res_date=tomorrow,
            slot=slot,
            guest_count=10,
            customer_name="Second Party",
            customer_contact="9222222222",
        )


@pytest.mark.django_db
def test_expired_pending_hold_releases_table(db):
    call_command("seed_cafe_data")
    tomorrow = timezone.localtime(timezone.now()).date() + timedelta(days=3)
    slot = time(20, 0)

    res1, _, _ = create_reservation(
        res_date=tomorrow,
        slot=slot,
        guest_count=10,
        customer_name="Abandoned Party",
        customer_contact="9333333333",
    )
    Reservation.objects.filter(pk=res1.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
    expired_count = expire_stale_holds()
    assert expired_count == 1

    res2, _, _ = create_reservation(
        res_date=tomorrow,
        slot=slot,
        guest_count=10,
        customer_name="New Party",
        customer_contact="9444444444",
    )
    assert res2.table.table_number == "T8"


@pytest.mark.django_db(transaction=True)
def test_concurrent_postgresql_threads_cannot_double_book(db):
    """Genuine multi-connection concurrency test when running against PostgreSQL."""
    if connection.vendor != "postgresql":
        pytest.skip("True multi-connection row-locking concurrency test requires PostgreSQL.")

    call_command("seed_cafe_data")
    tomorrow = timezone.localtime(timezone.now()).date() + timedelta(days=4)
    slot = time(21, 0)

    def attempt_booking(idx: int) -> bool:
        close_old_connections()
        try:
            create_reservation(
                res_date=tomorrow,
                slot=slot,
                guest_count=10,
                customer_name=f"Concurrent Guest {idx}",
                customer_contact=f"988888880{idx}",
            )
            return True
        except NoTableAvailableError:
            return False
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=5) as pool:
        outcomes = list(pool.map(attempt_booking, range(5)))

    assert outcomes.count(True) == 1
    assert outcomes.count(False) == 4
