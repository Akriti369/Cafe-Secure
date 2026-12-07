"""Scheduled maintenance command: expires stale reservation holds and abandoned unpaid orders."""

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.orders.models import Order
from apps.reservations.services import expire_stale_holds


class Command(BaseCommand):
    help = "Expire stale pending reservation holds and abandoned unpaid orders."

    def handle(self, *args, **options):
        now = timezone.now()
        expired_res = expire_stale_holds(now=now)
        expired_orders = Order.objects.filter(
            status=Order.Status.PENDING_PAYMENT,
            expires_at__isnull=False,
            expires_at__lte=now,
        ).update(status=Order.Status.EXPIRED, updated_at=now)
        self.stdout.write(
            self.style.SUCCESS(f"Expired {expired_res} reservation holds and {expired_orders} unpaid orders.")
        )
