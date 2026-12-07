"""Functional end-to-end tests for customer-facing café workflows."""

from datetime import timedelta

import pytest
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from apps.menu.models import MenuItem
from apps.orders.models import Order
from apps.orders.views import CHECKOUT_IDEM_SESSION_KEY
from apps.reservations.models import Reservation
from apps.reservations.views import CANCEL_TOKENS_SESSION_KEY


@pytest.fixture
def seeded_cafe(db):
    call_command("seed_cafe_data")


@pytest.mark.django_db
def test_public_pages_render_and_contain_brand_and_36_mall(client, seeded_cafe):
    for url_name in ("core:home", "core:about", "core:gallery", "core:location", "core:contact", "menu:list"):
        resp = client.get(reverse(url_name))
        assert resp.status_code == 200

    home_html = client.get(reverse("core:home")).content.decode("utf-8")
    assert "कॉफी" in home_html
    assert "Brewed for the pause." in home_html
    assert "36 Mall" in home_html

    menu_html = client.get(reverse("menu:list")).content.decode("utf-8")
    assert "Diet Coke" in menu_html
    assert "Margherita Pizza" in menu_html
    assert "Tiramisu" in menu_html


@pytest.mark.django_db
def test_find_your_drink_deterministic_recommender(client, seeded_cafe):
    resp = client.get(reverse("menu:find_your_drink"), {"temperature": "COLD", "caffeine": "yes", "flavor": "CLASSIC"})
    assert resp.status_code == 200
    assert "Recommended for You" in resp.content.decode("utf-8")


@pytest.mark.django_db
def test_cart_and_guest_checkout_pay_at_cafe(client, seeded_cafe):
    cappuccino = MenuItem.objects.get(slug="cappuccino")
    resp = client.post(reverse("cart:add"), {"item_id": cappuccino.id, "quantity": 2})
    assert resp.status_code == 302

    checkout_url = reverse("orders:checkout")
    assert client.get(checkout_url).status_code == 200
    idem_key = client.session[CHECKOUT_IDEM_SESSION_KEY]

    post_resp = client.post(
        checkout_url,
        {
            "customer_name": "Aarav Sharma",
            "customer_contact": "9876543210",
            "order_type": Order.OrderType.PICKUP,
            "payment_method": Order.PaymentMethod.PAY_AT_CAFE,
            "special_instructions": "Extra hot please",
            "idempotency_key": idem_key,
            "website": "",
        },
    )
    assert post_resp.status_code == 302
    assert "/orders/track/" in post_resp.url

    order = Order.objects.get(idempotency_key=idem_key)
    expected_subtotal = cappuccino.price_paise * 2
    expected_tax = (expected_subtotal * 5) // 100
    assert order.subtotal_paise == expected_subtotal
    assert order.total_paise == expected_subtotal + expected_tax

    track_resp = client.get(post_resp.url)
    assert track_resp.status_code == 200
    assert order.order_code in track_resp.content.decode("utf-8")


@pytest.mark.django_db
def test_guest_reservation_and_single_use_cancellation(client, seeded_cafe):
    tomorrow = (timezone.localtime(timezone.now()).date() + timedelta(days=1)).isoformat()
    resp = client.post(
        reverse("reservations:home"),
        {
            "reservation_date": tomorrow,
            "time_slot": "18:00",
            "guest_count": 2,
            "seating_preference": "WINDOW",
            "customer_name": "Meera",
            "customer_contact": "meera@example.com",
            "notes": "Quiet table",
            "website": "",
        },
    )
    assert resp.status_code == 302
    assert "/reservations/status/" in resp.url

    status_resp = client.get(resp.url)
    assert status_resp.status_code == 200

    res = Reservation.objects.first()
    cancel_token = client.session[CANCEL_TOKENS_SESSION_KEY][res.view_token_hash]

    cancel_resp = client.post(reverse("reservations:cancel", kwargs={"token": cancel_token}))
    assert cancel_resp.status_code == 302
    res.refresh_from_db()
    assert res.status == Reservation.Status.CANCELLED

    # Single-use cancel token cannot be replayed
    replay_resp = client.post(reverse("reservations:cancel", kwargs={"token": cancel_token}))
    assert replay_resp.status_code == 404
