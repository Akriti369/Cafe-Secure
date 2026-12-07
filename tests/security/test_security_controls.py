"""Comprehensive security regression tests covering payments, RBAC, MFA, Cloudflare, and fail-closed controls."""

from datetime import timedelta
import hashlib
import hmac
import json
import time
from unittest.mock import patch

import pyotp
import pytest
from django.conf import settings
from django.core.management import call_command
from django.test import override_settings
from django.test.client import RequestFactory
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import StaffUser
from apps.menu.models import MenuItem
from apps.orders.models import Order
from apps.payments.models import Payment, ProcessedWebhookEvent
from apps.reservations.models import Reservation
from apps.reservations.services import ReservationError, create_reservation, staff_transition_reservation
from apps.security.services import RateLimitBackendError, check_rate_limit, generate_scoped_token, get_client_ip


@pytest.fixture
def seeded_cafe(db):
    call_command("seed_cafe_data")


@pytest.mark.django_db
def test_security_headers_and_private_cache_control(client, seeded_cafe):
    resp = client.get(reverse("core:home"))
    assert "default-src 'self'" in resp["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in resp["Content-Security-Policy"]
    assert resp["X-Content-Type-Options"] == "nosniff"
    assert resp["X-Frame-Options"] == "DENY"

    staff_login_resp = client.get(reverse("accounts:login"))
    assert "no-store" in staff_login_resp["Cache-Control"]


@pytest.mark.django_db
def test_cart_rejects_negative_and_excessive_quantities(client, seeded_cafe):
    espresso = MenuItem.objects.get(slug="espresso")
    resp_neg = client.post(reverse("cart:add"), {"item_id": espresso.id, "quantity": -3}, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
    assert resp_neg.status_code == 400

    resp_huge = client.post(reverse("cart:add"), {"item_id": espresso.id, "quantity": 999}, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
    assert resp_huge.status_code == 400


@pytest.mark.django_db
def test_expired_or_unknown_order_token_returns_404(client, seeded_cafe):
    raw_token, digest = generate_scoped_token()
    Order.objects.create(
        order_code="KFI-EXPIRED-001",
        tracking_token_hash=digest,
        tracking_expires_at=timezone.now() - timedelta(minutes=1),
        customer_name="Guest",
        customer_contact="9876543210",
        subtotal_paise=20000,
        tax_paise=1000,
        total_paise=21000,
    )
    assert client.get(reverse("orders:track", kwargs={"token": raw_token})).status_code == 404
    assert client.get(reverse("orders:track", kwargs={"token": "nonexistent-token-123"})).status_code == 404


@pytest.mark.django_db
def test_razorpay_api_capture_verification_and_unpaid_order_block(client, seeded_cafe):
    _, digest = generate_scoped_token()
    order = Order.objects.create(
        order_code="KFI-PAY-001",
        tracking_token_hash=digest,
        tracking_expires_at=timezone.now() + timedelta(hours=24),
        customer_name="Guest",
        customer_contact="9876543210",
        payment_method=Order.PaymentMethod.ONLINE,
        status=Order.Status.PENDING_PAYMENT,
        subtotal_paise=20000,
        tax_paise=1000,
        total_paise=21000,
    )
    Payment.objects.create(order=order, razorpay_order_id="order_rp_test_1", amount_paise=21000)

    # Staff cannot bypass payment and confirm unpaid online order
    with pytest.raises(ValueError):
        order.transition_to(Order.Status.CONFIRMED)

    valid_sig = hmac.new(
        settings.RAZORPAY_KEY_SECRET.encode("utf-8"),
        b"order_rp_test_1|pay_valid_123",
        hashlib.sha256,
    ).hexdigest()

    # Authorized (not captured) payment at gateway MUST be rejected even with valid signature
    with patch("apps.payments.services.fetch_gateway_payment") as mock_fetch:
        mock_fetch.return_value = {
            "id": "pay_valid_123",
            "order_id": "order_rp_test_1",
            "amount": 21000,
            "currency": "INR",
            "status": "authorized",
        }
        resp_auth = client.post(
            reverse("payments:verify"),
            {
                "razorpay_order_id": "order_rp_test_1",
                "razorpay_payment_id": "pay_valid_123",
                "razorpay_signature": valid_sig,
            },
        )
        assert resp_auth.status_code == 400
        order.refresh_from_db()
        assert order.status == Order.Status.PENDING_PAYMENT

    # Captured payment with matching amount & order_id succeeds
    with patch("apps.payments.services.fetch_gateway_payment") as mock_fetch:
        mock_fetch.return_value = {
            "id": "pay_valid_123",
            "order_id": "order_rp_test_1",
            "amount": 21000,
            "currency": "INR",
            "status": "captured",
        }
        resp_ok = client.post(
            reverse("payments:verify"),
            {
                "razorpay_order_id": "order_rp_test_1",
                "razorpay_payment_id": "pay_valid_123",
                "razorpay_signature": valid_sig,
            },
        )
        assert resp_ok.status_code == 200
        order.refresh_from_db()
        assert order.status == Order.Status.CONFIRMED


@pytest.mark.django_db
def test_webhook_deduplication_and_invalid_signature(client, seeded_cafe):
    _, digest = generate_scoped_token()
    order = Order.objects.create(
        order_code="KFI-WH-001",
        tracking_token_hash=digest,
        tracking_expires_at=timezone.now() + timedelta(hours=24),
        customer_name="Guest",
        customer_contact="9876543210",
        status=Order.Status.PENDING_PAYMENT,
        subtotal_paise=20000,
        tax_paise=1000,
        total_paise=21000,
    )
    Payment.objects.create(order=order, razorpay_order_id="order_wh_1", amount_paise=21000)

    body = json.dumps(
        {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_wh_1",
                        "order_id": "order_wh_1",
                        "amount": 21000,
                        "currency": "INR",
                        "status": "captured",
                    }
                }
            },
        }
    ).encode("utf-8")
    sig = hmac.new(settings.RAZORPAY_WEBHOOK_SECRET.encode("utf-8"), body, hashlib.sha256).hexdigest()

    # Invalid signature rejected
    assert (
        client.post(
            reverse("payments:webhook"),
            data=body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE="bad_sig",
        ).status_code
        == 400
    )

    # First valid webhook processes & records event_id
    assert (
        client.post(
            reverse("payments:webhook"),
            data=body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=sig,
            HTTP_X_RAZORPAY_EVENT_ID="evt_unique_001",
        ).status_code
        == 200
    )
    assert ProcessedWebhookEvent.objects.filter(event_id="evt_unique_001").exists()

    # Replay of same event_id is idempotent
    assert (
        client.post(
            reverse("payments:webhook"),
            data=body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE=sig,
            HTTP_X_RAZORPAY_EVENT_ID="evt_unique_001",
        ).status_code
        == 200
    )


@pytest.mark.django_db
def test_staff_rbac_session_revocation_and_mfa_replay_prevention(client, seeded_cafe):
    assert client.get(reverse("dashboard:index")).status_code == 302

    secret = pyotp.random_base32()
    manager = StaffUser.objects.create_user(
        username="manager_one",
        password="StrongPassword!234",
        is_staff=True,
        role=StaffUser.Role.MANAGER,
        mfa_enabled=True,
    )
    manager.set_mfa_secret(secret)
    manager.save()

    # Login first
    login_resp = client.post(reverse("accounts:login"), {"username": "manager_one", "password": "StrongPassword!234"})
    assert login_resp.status_code == 302
    assert reverse("accounts:mfa_verify") in login_resp.url

    # Valid TOTP code succeeds
    code = pyotp.TOTP(secret).at(int(time.time()))
    mfa_resp = client.post(reverse("accounts:mfa_verify"), {"code": code})
    assert mfa_resp.status_code == 302
    assert client.get(reverse("dashboard:index")).status_code == 200

    # Replaying the SAME TOTP code fails
    session = client.session
    session["mfa_verified"] = False
    session.save()
    replay_resp = client.post(reverse("accounts:mfa_verify"), {"code": code})
    assert replay_resp.status_code == 200
    assert "Invalid or already used" in replay_resp.content.decode("utf-8")

    # Revoking sessions invalidates existing session
    session["mfa_verified"] = True
    session.save()
    manager.revoke_sessions()
    assert client.get(reverse("dashboard:index")).status_code == 302


@pytest.mark.django_db
@override_settings(CF_ACCESS_ENABLED=True, CF_ACCESS_TEAM_DOMAIN="demo.cloudflareaccess.com", CF_ACCESS_AUD="aud-123")
def test_cloudflare_access_rejects_missing_or_forged_jwt(client, seeded_cafe):
    assert client.get(reverse("accounts:login")).status_code == 403
    assert client.get(reverse("accounts:login"), HTTP_CF_ACCESS_JWT_ASSERTION="forged.jwt.token").status_code == 403


@pytest.mark.django_db
@override_settings(SECURITY_FAIL_CLOSED=True, REDIS_URL="")
def test_rate_limit_fails_closed_when_redis_missing():
    with pytest.raises(RateLimitBackendError):
        check_rate_limit("login", "1.2.3.4", limit=5, window_seconds=60)


@pytest.mark.django_db
def test_untrusted_proxy_cannot_spoof_cf_connecting_ip():
    rf = RequestFactory()
    req = rf.get("/", REMOTE_ADDR="203.0.113.99", HTTP_CF_CONNECTING_IP="1.1.1.1")
    assert get_client_ip(req) == "203.0.113.99"


@pytest.mark.django_db
def test_staff_cannot_confirm_expired_pending_reservation(seeded_cafe):
    tomorrow = timezone.localtime(timezone.now()).date() + timedelta(days=2)
    res, _, _ = create_reservation(
        res_date=tomorrow,
        slot=timezone.datetime.strptime("18:00", "%H:%M").time(),
        guest_count=2,
        customer_name="Expired Guest",
        customer_contact="9000000001",
    )
    Reservation.objects.filter(pk=res.pk).update(expires_at=timezone.now() - timedelta(minutes=5))
    with pytest.raises(ReservationError):
        staff_transition_reservation(res.reservation_code, Reservation.Status.CONFIRMED)
    res.refresh_from_db()
    assert res.status == Reservation.Status.EXPIRED


@pytest.mark.django_db
def test_xss_payload_is_escaped_in_menu_search(client, seeded_cafe):
    payload = "<script>alert(1)</script>"
    resp = client.get(reverse("menu:list"), {"q": payload})
    body = resp.content.decode("utf-8")
    assert payload not in body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body


@pytest.mark.django_db
def test_staff_mfa_enrollment_flow(client, seeded_cafe):
    staff = StaffUser.objects.create_user(
        username="mfa_enrollee",
        password="StrongPassword!234",
        is_staff=True,
        role=StaffUser.Role.ORDER_STAFF,
    )
    client.post(reverse("accounts:login"), {"username": "mfa_enrollee", "password": "StrongPassword!234"})

    setup_resp = client.get(reverse("accounts:mfa_setup"))
    assert setup_resp.status_code == 200
    secret = client.session["pending_mfa_secret"]
    code = pyotp.TOTP(secret).at(int(time.time()))

    post_resp = client.post(reverse("accounts:mfa_setup"), {"code": code})
    assert post_resp.status_code == 200
    assert "MFA is now active" in post_resp.content.decode("utf-8")

    staff.refresh_from_db()
    assert staff.mfa_enabled is True
    assert len(staff.recovery_code_hashes) == 6


def test_circuit_breaker_opens_and_retries_with_backoff():
    from apps.security.resilience import CircuitBreaker, CircuitOpenError, retry_with_backoff

    cb = CircuitBreaker("test_cb", failure_threshold=2, recovery_timeout=60.0)
    for _ in range(2):
        with pytest.raises(RuntimeError):
            cb.call(lambda: (_ for _ in ()).throw(RuntimeError("boom")))

    with pytest.raises(CircuitOpenError):
        cb.call(lambda: "should_not_run")

    attempts = {"count": 0}

    def flaky():
        attempts["count"] += 1
        if attempts["count"] < 2:
            raise ValueError("transient")
        return "ok"

    assert retry_with_backoff(flaky, retries=2, base_delay=0.01) == "ok"
    assert attempts["count"] == 2
