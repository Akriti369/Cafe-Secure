"""Security and functional regression tests for server-side checkout coupon codes."""

from pathlib import Path
from unittest.mock import patch

import pytest
from django.core.management import call_command
from django.urls import reverse

from apps.menu.models import MenuItem
from apps.orders.models import Order
from apps.orders.views import CHECKOUT_IDEM_SESSION_KEY


@pytest.fixture
def seeded_cafe(db):
    call_command("seed_cafe_data")


def _setup_checkout(client):
    cappuccino = MenuItem.objects.get(slug="cappuccino")
    client.post(reverse("cart:add"), {"item_id": cappuccino.id, "quantity": 1})
    client.get(reverse("orders:checkout"))
    return cappuccino, client.session[CHECKOUT_IDEM_SESSION_KEY]


@pytest.mark.django_db
def test_coupon_salman20_and_gu10_server_side_discounts(client, seeded_cafe):
    cappuccino, idem1 = _setup_checkout(client)
    with patch("apps.payments.services.get_razorpay_client") as mock_rp:
        mock_rp.return_value.order.create.return_value = {"id": "order_rp_salman20"}
        resp = client.post(
            reverse("orders:checkout"),
            {
                "customer_name": "Test User",
                "customer_contact": "9876543210",
                "order_type": Order.OrderType.PICKUP,
                "payment_method": Order.PaymentMethod.ONLINE,
                "coupon_code": "salman20",
                "idempotency_key": idem1,
                "website": "",
                # Client tampering fields must be ignored
                "discount_paise": "999999",
                "total_paise": "100",
            },
        )
    assert resp.status_code == 200
    order1 = Order.objects.get(idempotency_key=idem1)
    expected_disc = (cappuccino.price_paise * 20) // 100
    expected_sub_after = cappuccino.price_paise - expected_disc
    expected_tax = (expected_sub_after * 5) // 100
    assert order1.coupon_code == "SALMAN20"
    assert order1.discount_paise == expected_disc
    assert order1.total_paise == expected_sub_after + expected_tax

    # Second order with GU10
    _, idem2 = _setup_checkout(client)
    with patch("apps.payments.services.get_razorpay_client") as mock_rp:
        mock_rp.return_value.order.create.return_value = {"id": "order_rp_gu10"}
        resp2 = client.post(
            reverse("orders:checkout"),
            {
                "customer_name": "Test User 2",
                "customer_contact": "9876543211",
                "order_type": Order.OrderType.PICKUP,
                "payment_method": Order.PaymentMethod.ONLINE,
                "coupon_code": "  gu10 ",
                "idempotency_key": idem2,
                "website": "",
            },
        )
    assert resp2.status_code == 200
    order2 = Order.objects.get(idempotency_key=idem2)
    expected_disc2 = (cappuccino.price_paise * 10) // 100
    expected_sub_after2 = cappuccino.price_paise - expected_disc2
    expected_tax2 = (expected_sub_after2 * 5) // 100
    assert order2.coupon_code == "GU10"
    assert order2.discount_paise == expected_disc2
    assert order2.total_paise == expected_sub_after2 + expected_tax2


@pytest.mark.django_db
def test_invalid_and_sqli_coupon_codes_rejected_without_discount(client, seeded_cafe):
    _, idem = _setup_checkout(client)
    for bad_code in ("FAKE50", "SALMAN20' OR '1'='1", "GU10; DROP TABLE orders_order;--", "' OR 1=1--"):
        resp = client.post(
            reverse("orders:checkout"),
            {
                "customer_name": "SQLi Tester",
                "customer_contact": "9876543210",
                "order_type": Order.OrderType.PICKUP,
                "payment_method": Order.PaymentMethod.ONLINE,
                "coupon_code": bad_code,
                "idempotency_key": idem,
                "website": "",
            },
        )
        assert resp.status_code == 400
        body = resp.content.decode("utf-8")
        assert "Invalid coupon code" in body or "at most 24 characters" in body
        if "SALMAN20" not in bad_code:
            assert "SALMAN20" not in body
        if "GU10" not in bad_code:
            assert "GU10" not in body
        assert Order.objects.filter(idempotency_key=idem).exists() is False


@pytest.mark.django_db
def test_coupon_enumeration_rate_limited(client, seeded_cafe):
    _, idem = _setup_checkout(client)
    for _ in range(15):
        client.post(
            reverse("orders:checkout"),
            {
                "customer_name": "Brute Tester",
                "customer_contact": "9876543210",
                "order_type": Order.OrderType.PICKUP,
                "payment_method": Order.PaymentMethod.ONLINE,
                "coupon_code": "GUESS99",
                "idempotency_key": idem,
                "website": "",
            },
        )
    blocked = client.post(
        reverse("orders:checkout"),
        {
            "customer_name": "Brute Tester",
            "customer_contact": "9876543210",
            "order_type": Order.OrderType.PICKUP,
            "payment_method": Order.PaymentMethod.ONLINE,
            "coupon_code": "SALMAN20",
            "idempotency_key": idem,
            "website": "",
        },
    )
    assert blocked.status_code == 429


def test_coupon_codes_never_exposed_in_static_js_or_checkout_html():
    for js_file in Path("static/js").rglob("*.js"):
        content = js_file.read_text(encoding="utf-8")
        assert "SALMAN20" not in content
        assert "GU10" not in content

    checkout_html = Path("templates/orders/checkout.html").read_text(encoding="utf-8")
    assert "SALMAN20" not in checkout_html
    assert "GU10" not in checkout_html
