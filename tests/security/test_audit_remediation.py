"""Defensive regression tests verifying audit remediation across auth, payments, proxy IP, Turnstile, quotas, and Decimal pricing."""

from datetime import timedelta
from decimal import Decimal
import time
from unittest.mock import MagicMock, patch

import pyotp
import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import override_settings
from django.test.client import RequestFactory
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import StaffUser
from apps.menu.models import MenuItem
from apps.orders.models import Order
from apps.payments.models import Payment
from apps.payments.services import (
    PaymentVerificationError,
    create_razorpay_order,
    issue_refund,
    process_failed_payment,
    process_verified_payment,
)
from apps.security.services import (
    get_client_ip,
    normalize_and_validate_contact,
    verify_turnstile,
)


@pytest.fixture
def seeded_cafe(db):
    call_command("seed_cafe_data")


def _create_staff_user(username="staff_audit", password="StrongAuditPassword!2026", role=StaffUser.Role.MANAGER, mfa=True):
    user = StaffUser.objects.create_user(username=username, password=password, is_staff=True, role=role)
    if mfa:
        secret = pyotp.random_base32()
        user.set_mfa_secret(secret)
        user.mfa_enabled = True
        user.last_totp_step = 0
        user.save(update_fields=["mfa_secret_encrypted", "mfa_enabled", "last_totp_step"])
        return user, secret
    return user, ""


def _login_session(client, user, *, mfa_verified=True, auth_age_seconds=0):
    client.force_login(user)
    session = client.session
    now = int(time.time())
    session["staff_session_version"] = user.session_version
    session["mfa_verified"] = mfa_verified
    session["auth_login_ts"] = now - auth_age_seconds
    session["auth_last_seen_ts"] = now
    session.save()


@pytest.mark.django_db
def test_mfa_reenrollment_requires_verified_mfa_fresh_auth_and_password(client, seeded_cafe):
    user, old_secret = _create_staff_user(username="mfa_guard")
    setup_url = reverse("accounts:mfa_setup")

    # 1. Unverified MFA session cannot access re-enrollment
    _login_session(client, user, mfa_verified=False)
    resp = client.get(setup_url)
    assert resp.status_code == 302
    assert reverse("accounts:mfa_verify") in resp.url

    # 2. Stale authentication (>10 min) cannot re-enroll
    _login_session(client, user, mfa_verified=True, auth_age_seconds=900)
    resp = client.get(setup_url)
    assert resp.status_code == 403

    # 3. Fresh + MFA verified, but WRONG password fails and keeps old secret
    _login_session(client, user, mfa_verified=True, auth_age_seconds=0)
    assert client.get(setup_url).status_code == 200
    pending_secret = client.session["pending_mfa_secret"]
    code = pyotp.TOTP(pending_secret).now()
    bad_resp = client.post(setup_url, {"code": code, "current_password": "WrongPassword!123"})
    assert bad_resp.status_code == 200
    assert "Current password verification failed" in bad_resp.content.decode("utf-8")
    user.refresh_from_db()
    assert user.get_mfa_secret() == old_secret

    # 4. Valid password replaces secret and increments session_version (revokes other sessions)
    old_version = user.session_version
    ok_resp = client.post(setup_url, {"code": code, "current_password": "StrongAuditPassword!2026"})
    assert ok_resp.status_code == 200
    user.refresh_from_db()
    assert user.get_mfa_secret() == pending_secret
    assert user.session_version == old_version + 1
    assert client.session["staff_session_version"] == user.session_version


@pytest.mark.django_db
def test_mfa_recovery_code_revokes_other_sessions(client, seeded_cafe):
    user, _ = _create_staff_user(username="mfa_recovery_user")
    recovery_codes = user.generate_recovery_codes(count=2)
    old_version = user.session_version

    _login_session(client, user, mfa_verified=False)
    resp = client.post(reverse("accounts:mfa_verify"), {"code": recovery_codes[0]})
    assert resp.status_code == 302
    assert reverse("dashboard:index") in resp.url

    user.refresh_from_db()
    assert user.session_version == old_version + 1
    assert client.session["mfa_verified"] is True
    assert client.session["staff_session_version"] == user.session_version
    # Single-use recovery code cannot be replayed
    assert user.consume_recovery_code(recovery_codes[0]) is False


@pytest.mark.django_db
def test_mfa_account_level_throttling_across_ips(client, seeded_cafe):
    user, _ = _create_staff_user(username="mfa_throttle_user")
    _login_session(client, user, mfa_verified=False)
    url = reverse("accounts:mfa_verify")

    with patch("apps.accounts.views.check_rate_limit") as mock_rl:
        # IP+account allows, account-level blocks
        mock_rl.side_effect = [(True, 5), (False, 0)]
        resp = client.post(url, {"code": "000000"})
        assert resp.status_code == 429


@pytest.mark.django_db
def test_failed_payment_can_reconcile_subsequent_captured_payment(seeded_cafe):
    order = Order.objects.create(
        order_code="KFI-RETRY-001",
        tracking_token_hash="a" * 64,
        tracking_expires_at=timezone.now() + timedelta(hours=24),
        customer_name="Retry Guest",
        customer_contact="9876543210",
        payment_method=Order.PaymentMethod.ONLINE,
        status=Order.Status.PENDING_PAYMENT,
        subtotal_paise=20000,
        tax_paise=1000,
        total_paise=21000,
    )
    payment = Payment.objects.create(order=order, razorpay_order_id="order_rp_retry_1", amount_paise=21000, currency="INR")

    process_failed_payment("order_rp_retry_1", event_id="evt_fail_1")
    payment.refresh_from_db()
    assert payment.status == Payment.Status.FAILED

    # Subsequent legitimate capture on same payment MUST reconcile
    captured = process_verified_payment("order_rp_retry_1", "pay_retry_ok_1", amount_paise=21000, currency="INR")
    order.refresh_from_db()
    assert captured.status == Payment.Status.CAPTURED
    assert order.status == Order.Status.CONFIRMED

    # Retry order creation on a FAILED payment updates row in-place
    order2 = Order.objects.create(
        order_code="KFI-RETRY-002",
        tracking_token_hash="b" * 64,
        tracking_expires_at=timezone.now() + timedelta(hours=24),
        customer_name="Retry Guest 2",
        customer_contact="9876543211",
        payment_method=Order.PaymentMethod.ONLINE,
        status=Order.Status.PENDING_PAYMENT,
        subtotal_paise=20000,
        tax_paise=1000,
        total_paise=21000,
    )
    failed_p2 = Payment.objects.create(
        order=order2,
        razorpay_order_id="order_rp_old_fail",
        amount_paise=21000,
        currency="INR",
        status=Payment.Status.FAILED,
    )
    with patch("apps.payments.services.get_razorpay_client") as mock_rp:
        mock_rp.return_value.order.create.return_value = {"id": "order_rp_new_attempt"}
        reused = create_razorpay_order(order2)
    assert reused.pk == failed_p2.pk
    assert reused.razorpay_order_id == "order_rp_new_attempt"
    assert reused.status == Payment.Status.CREATED


@pytest.mark.django_db
def test_refund_gateway_error_sanitized(seeded_cafe):
    admin, _ = _create_staff_user(username="refund_admin", role=StaffUser.Role.MANAGER)
    order = Order.objects.create(
        order_code="KFI-REFUND-ERR",
        tracking_token_hash="c" * 64,
        tracking_expires_at=timezone.now() + timedelta(hours=24),
        customer_name="Refund Guest",
        customer_contact="9876543212",
        payment_method=Order.PaymentMethod.ONLINE,
        status=Order.Status.CONFIRMED,
        subtotal_paise=20000,
        tax_paise=1000,
        total_paise=21000,
    )
    Payment.objects.create(
        order=order,
        razorpay_order_id="order_rp_ref_err",
        razorpay_payment_id="pay_rp_ref_err",
        amount_paise=21000,
        currency="INR",
        status=Payment.Status.CAPTURED,
    )
    with patch("apps.payments.services.get_razorpay_client") as mock_rp:
        mock_rp.return_value.payment.refund.side_effect = RuntimeError("internal_secret_leak_xyz")
        with pytest.raises(PaymentVerificationError) as exc_info:
            issue_refund(order, actor=admin)
    assert "internal_secret_leak_xyz" not in str(exc_info.value)


def test_proxy_ip_does_not_trust_spoofed_cf_header_without_cf_access():
    rf = RequestFactory()
    req = rf.get(
        "/",
        REMOTE_ADDR="127.0.0.1",
        HTTP_CF_CONNECTING_IP="1.2.3.4",
        HTTP_X_VERCEL_FORWARDED_FOR="5.6.7.8",
    )
    with override_settings(TRUSTED_PROXY_IPS=["127.0.0.1"], CF_ACCESS_ENABLED=False, TRUST_CF_CONNECTING_IP=False, IS_VERCEL=True):
        assert get_client_ip(req) == "5.6.7.8"
    with override_settings(TRUSTED_PROXY_IPS=["127.0.0.1"], CF_ACCESS_ENABLED=True, IS_VERCEL=True):
        assert get_client_ip(req) == "1.2.3.4"


def test_turnstile_rejects_missing_action_and_wrong_hostname():
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"success": True, "hostname": "cafe-secure.vercel.app"}  # missing action
    with override_settings(TURNSTILE_ENABLED=True, TURNSTILE_SECRET_KEY="sec", TURNSTILE_EXPECTED_HOSTNAMES=["cafe-secure.vercel.app"]):
        with patch("apps.security.services.requests.post", return_value=mock_resp):
            assert verify_turnstile("tok", expected_action="checkout") is False

    mock_resp.json.return_value = {"success": True, "hostname": "evil.example", "action": "checkout"}
    with override_settings(TURNSTILE_ENABLED=True, TURNSTILE_SECRET_KEY="sec", TURNSTILE_EXPECTED_HOSTNAMES=["cafe-secure.vercel.app"]):
        with patch("apps.security.services.requests.post", return_value=mock_resp):
            assert verify_turnstile("tok", expected_action="checkout") is False

    mock_resp.json.return_value = {"success": True, "hostname": "cafe-secure.vercel.app", "action": "checkout"}
    with override_settings(TURNSTILE_ENABLED=True, TURNSTILE_SECRET_KEY="sec", TURNSTILE_EXPECTED_HOSTNAMES=["cafe-secure.vercel.app"]):
        with patch("apps.security.services.requests.post", return_value=mock_resp):
            assert verify_turnstile("tok", expected_action="checkout") is True


def test_contact_normalization_and_validation():
    assert normalize_and_validate_contact("  User@Example.COM ") == "user@example.com"
    # Equivalent Indian phone formats MUST normalize canonically to the same E.164 value
    assert normalize_and_validate_contact("+91 98765-43210") == "+919876543210"
    assert normalize_and_validate_contact("98765 43210") == "+919876543210"
    assert normalize_and_validate_contact("09876543210") == "+919876543210"
    assert normalize_and_validate_contact("919876543210") == "+919876543210"
    assert normalize_and_validate_contact("0091 9876543210") == "+919876543210"
    for invalid in ("--------", "+++---", "123", "not-an-email@", ""):
        with pytest.raises(ValidationError):
            normalize_and_validate_contact(invalid)


@pytest.mark.django_db
def test_menu_decimal_pricing_and_dashboard_rbac(client, seeded_cafe):
    manager, _ = _create_staff_user(username="dec_manager", role=StaffUser.Role.MANAGER)
    _login_session(client, manager, mfa_verified=True)
    espresso = MenuItem.objects.get(slug="espresso")

    # Exact Decimal conversion: 19.99 -> 1999 (float bug would produce 1998)
    resp = client.post(
        reverse("dashboard:menu_update", kwargs={"item_id": espresso.id}),
        {"price_rupees": "19.99", "is_available": "on"},
    )
    assert resp.status_code == 302
    espresso.refresh_from_db()
    assert espresso.price_paise == 1999
    assert espresso.price_rupees == Decimal("19.99")

    # Reject >2 decimal places
    client.post(
        reverse("dashboard:menu_update", kwargs={"item_id": espresso.id}),
        {"price_rupees": "25.999", "is_available": "on"},
    )
    espresso.refresh_from_db()
    assert espresso.price_paise == 1999

    # RESERVATION_STAFF must not see order revenue on dashboard index
    res_staff, _ = _create_staff_user(username="res_only", role=StaffUser.Role.RESERVATION_STAFF)
    _login_session(client, res_staff, mfa_verified=True)
    dash_html = client.get(reverse("dashboard:index")).content.decode("utf-8")
    assert "Verified Revenue" not in dash_html
    assert "Recent Orders" not in dash_html
    assert "Active Reservations" in dash_html


@pytest.mark.django_db
@override_settings(CONTACT_VERIFICATION_REQUIRED=True)
def test_reservation_blocks_unverified_contact_when_required(client, seeded_cafe):
    tomorrow = (timezone.localtime(timezone.now()).date() + timedelta(days=1)).isoformat()
    resp = client.post(
        reverse("reservations:home"),
        {
            "reservation_date": tomorrow,
            "time_slot": "18:00",
            "guest_count": 2,
            "seating_preference": "WINDOW",
            "customer_name": "OTP Guest",
            "customer_contact": "otp@example.com",
            "notes": "",
            "website": "",
        },
    )
    assert resp.status_code == 400
    assert "Contact verification is required" in resp.content.decode("utf-8")


@pytest.mark.django_db
def test_payment_attempt_history_and_refund_idempotency(seeded_cafe):
    from apps.payments.models import PaymentAttempt

    order = Order.objects.create(
        order_code="KFI-ATTEMPT-001",
        tracking_token_hash="d" * 64,
        tracking_expires_at=timezone.now() + timedelta(hours=24),
        customer_name="Attempt Guest",
        customer_contact="+919876543210",
        payment_method=Order.PaymentMethod.ONLINE,
        status=Order.Status.PENDING_PAYMENT,
        subtotal_paise=20000,
        tax_paise=1000,
        total_paise=21000,
    )
    with patch("apps.payments.services.get_razorpay_client") as mock_rp:
        mock_rp.return_value.order.create.side_effect = [
            {"id": "order_attempt_1"},
            {"id": "order_attempt_2"},
        ]
        p1 = create_razorpay_order(order)
        assert p1.razorpay_order_id == "order_attempt_1"
        process_failed_payment("order_attempt_1", event_id="evt_att_fail_1")
        p2 = create_razorpay_order(order)
        assert p2.razorpay_order_id == "order_attempt_2"

    assert PaymentAttempt.objects.filter(payment=p2).count() == 2
    # Delayed capture on attempt 2 succeeds
    captured = process_verified_payment("order_attempt_2", "pay_att_2", amount_paise=21000, currency="INR")
    assert captured.status == Payment.Status.CAPTURED

    # Duplicate delayed capture on attempt 1 flags reconciliation_required
    with pytest.raises(PaymentVerificationError, match="Conflicting payment ID"):
        process_verified_payment("order_attempt_1", "pay_att_1_dup", amount_paise=21000, currency="INR")
    captured.refresh_from_db()
    assert captured.reconciliation_required is True

    # Refund idempotency: second call returns existing refunded payment without re-hitting gateway
    admin, _ = _create_staff_user(username="refund_idem_admin", role=StaffUser.Role.MANAGER)
    with patch("apps.payments.services.get_razorpay_client") as mock_rp:
        mock_rp.return_value.payment.refund.return_value = {"id": "rfnd_idem_1"}
        r1 = issue_refund(order, actor=admin)
        r2 = issue_refund(order, actor=admin)
    assert r1.refund_id == "rfnd_idem_1"
    assert r2.refund_id == "rfnd_idem_1"
    assert mock_rp.return_value.payment.refund.call_count == 1


@pytest.mark.django_db
def test_pay_at_cafe_requires_confirmation_and_payment_before_completion(seeded_cafe):
    order = Order.objects.create(
        order_code="KFI-CAFE-001",
        tracking_token_hash="e" * 64,
        tracking_expires_at=timezone.now() + timedelta(hours=24),
        customer_name="Cafe Guest",
        customer_contact="+919876543210",
        payment_method=Order.PaymentMethod.PAY_AT_CAFE,
        status=Order.Status.READY,
        subtotal_paise=20000,
        tax_paise=1000,
        total_paise=21000,
    )
    assert order.can_transition_to(Order.Status.COMPLETED) is False


def test_turnstile_templates_include_expected_data_action():
    from pathlib import Path

    checkout_html = Path("templates/orders/checkout.html").read_text(encoding="utf-8")
    reserve_html = Path("templates/reservations/reserve.html").read_text(encoding="utf-8")
    assert 'data-action="checkout"' in checkout_html
    assert 'data-action="reservation"' in reserve_html


@pytest.mark.django_db
def test_reservation_otp_send_and_verify_workflow(client, seeded_cafe):
    from django.core import mail
    import re

    send_url = reverse("reservations:otp_send")
    verify_url = reverse("reservations:otp_verify")
    with override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
        send_resp = client.post(send_url, {"customer_contact": "GuestOTP@Example.COM"})
        assert send_resp.status_code == 200
        assert len(mail.outbox) == 1
        match = re.search(r"\b(\d{6})\b", mail.outbox[0].body)
        assert match is not None
        otp_code = match.group(1)

        # Wrong OTP fails
        bad_resp = client.post(verify_url, {"customer_contact": "guestotp@example.com", "otp": "000000" if otp_code != "000000" else "111111"})
        assert bad_resp.status_code == 400

        # Valid OTP succeeds and marks contact verified in session
        ok_resp = client.post(verify_url, {"customer_contact": "guestotp@example.com", "otp": otp_code})
        assert ok_resp.status_code == 200
        assert ok_resp.json()["status"] == "verified"

        # Replay fails (single-use)
        replay_resp = client.post(verify_url, {"customer_contact": "guestotp@example.com", "otp": otp_code})
        assert replay_resp.status_code == 400
