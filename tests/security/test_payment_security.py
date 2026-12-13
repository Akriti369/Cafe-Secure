"""Focused payment security, receipt authorization, Pay-at-Café, and PostgreSQL concurrency tests."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import hashlib
import hmac
import json
from unittest.mock import patch

import pytest
from django.conf import settings
from django.core.management import call_command
from django.db import IntegrityError, close_old_connections, transaction
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import StaffUser
from apps.menu.models import MenuItem
from apps.orders.models import Order
from apps.payments.models import Payment
from apps.payments.services import PaymentVerificationError, process_verified_payment, verify_and_capture_callback
from apps.security.models import AuditLog, SecurityEvent
from apps.security.services import generate_scoped_token


@pytest.fixture
def seeded_cafe(db):
    call_command("seed_cafe_data")


def _make_order_with_payment(*, status=Order.Status.PENDING_PAYMENT, payment_method=Order.PaymentMethod.ONLINE, rp_order_id="order_rp_sec_1"):
    raw_token, digest = generate_scoped_token()
    order = Order.objects.create(
        order_code=f"KFI-SEC-{raw_token[:6].upper()}",
        tracking_token_hash=digest,
        tracking_expires_at=timezone.now() + timedelta(hours=24),
        customer_name="Security Tester",
        customer_contact="9876543210",
        payment_method=payment_method,
        status=status,
        subtotal_paise=20000,
        tax_paise=1000,
        total_paise=21000,
    )
    payment = None
    if payment_method == Order.PaymentMethod.ONLINE:
        payment = Payment.objects.create(
            order=order,
            razorpay_order_id=rp_order_id,
            amount_paise=21000,
            currency="INR",
        )
    return order, payment, raw_token


def _sign_rp(rp_order_id: str, rp_payment_id: str) -> str:
    payload = f"{rp_order_id}|{rp_payment_id}".encode("utf-8")
    return hmac.new(settings.RAZORPAY_KEY_SECRET.encode("utf-8"), payload, hashlib.sha256).hexdigest()


@pytest.mark.django_db
def test_zero_amount_and_underpayment_rejected(seeded_cafe):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            _, digest = generate_scoped_token()
            Order.objects.create(
                order_code="KFI-ZERO-001",
                tracking_token_hash=digest,
                tracking_expires_at=timezone.now() + timedelta(hours=24),
                customer_name="Zero Guest",
                customer_contact="9876543210",
                subtotal_paise=0,
                tax_paise=0,
                total_paise=0,
            )

    order, payment, _ = _make_order_with_payment(rp_order_id="order_rp_underpay")
    with pytest.raises(PaymentVerificationError, match="does not match"):
        process_verified_payment("order_rp_underpay", "pay_under_0", amount_paise=0, currency="INR")
    with pytest.raises(PaymentVerificationError, match="does not match"):
        process_verified_payment("order_rp_underpay", "pay_under_100", amount_paise=100, currency="INR")

    order.refresh_from_db()
    assert order.status == Order.Status.PENDING_PAYMENT
    assert order.is_paid() is False


@pytest.mark.django_db
def test_client_side_price_manipulation_ignored(client, seeded_cafe):
    espresso = MenuItem.objects.get(slug="espresso")
    client.post(reverse("cart:add"), {"item_id": espresso.id, "quantity": 1, "price": 1})
    client.get(reverse("orders:checkout"))
    idem_key = client.session["checkout_idem_key_v1"]

    with patch("apps.payments.services.get_razorpay_client") as mock_rp:
        mock_rp.return_value.order.create.return_value = {"id": "order_rp_price_check"}
        resp = client.post(
            reverse("orders:checkout"),
            {
                "idempotency_key": idem_key,
                "customer_name": "Tamper Guest",
                "customer_contact": "9876543210",
                "order_type": Order.OrderType.PICKUP,
                "payment_method": Order.PaymentMethod.ONLINE,
                "total_paise": 100,
                "subtotal_paise": 100,
            },
        )
    assert resp.status_code == 200
    order = Order.objects.get(idempotency_key=idem_key)
    expected_tax = (espresso.price_paise * 5) // 100
    assert order.subtotal_paise == espresso.price_paise
    assert order.total_paise == espresso.price_paise + expected_tax


@pytest.mark.django_db
def test_invalid_signature_order_mismatch_uncaptured_and_replay_rejected(client, seeded_cafe):
    order1, _, _ = _make_order_with_payment(rp_order_id="order_rp_mismatch_1")
    order2, _, _ = _make_order_with_payment(rp_order_id="order_rp_replay_2")

    # 1. Invalid signature
    resp_sig = client.post(
        reverse("payments:verify"),
        {
            "razorpay_order_id": "order_rp_mismatch_1",
            "razorpay_payment_id": "pay_bad_sig",
            "razorpay_signature": "deadbeef",
        },
    )
    assert resp_sig.status_code == 400

    # 2. Razorpay order ID mismatch
    sig1 = _sign_rp("order_rp_mismatch_1", "pay_mismatch_1")
    with patch("apps.payments.services.fetch_gateway_payment") as mock_fetch:
        mock_fetch.return_value = {
            "id": "pay_mismatch_1",
            "order_id": "order_rp_DIFFERENT",
            "status": "captured",
            "amount": 21000,
            "currency": "INR",
        }
        resp_mismatch = client.post(
            reverse("payments:verify"),
            {
                "razorpay_order_id": "order_rp_mismatch_1",
                "razorpay_payment_id": "pay_mismatch_1",
                "razorpay_signature": sig1,
            },
        )
    assert resp_mismatch.status_code == 400

    # 3. Authorized but uncaptured payment
    with patch("apps.payments.services.fetch_gateway_payment") as mock_fetch:
        mock_fetch.return_value = {
            "id": "pay_auth_only",
            "order_id": "order_rp_mismatch_1",
            "status": "authorized",
            "amount": 21000,
            "currency": "INR",
        }
        resp_auth = client.post(
            reverse("payments:verify"),
            {
                "razorpay_order_id": "order_rp_mismatch_1",
                "razorpay_payment_id": "pay_auth_only",
                "razorpay_signature": _sign_rp("order_rp_mismatch_1", "pay_auth_only"),
            },
        )
    assert resp_auth.status_code == 400

    # 4. Capture order1, then replay pay_valid_1 against order2 -> rejected
    with patch("apps.payments.services.fetch_gateway_payment") as mock_fetch:
        mock_fetch.return_value = {
            "id": "pay_valid_1",
            "order_id": "order_rp_mismatch_1",
            "status": "captured",
            "amount": 21000,
            "currency": "INR",
        }
        ok = client.post(
            reverse("payments:verify"),
            {
                "razorpay_order_id": "order_rp_mismatch_1",
                "razorpay_payment_id": "pay_valid_1",
                "razorpay_signature": _sign_rp("order_rp_mismatch_1", "pay_valid_1"),
            },
        )
        assert ok.status_code == 200

    with patch("apps.payments.services.fetch_gateway_payment") as mock_fetch:
        mock_fetch.return_value = {
            "id": "pay_valid_1",
            "order_id": "order_rp_replay_2",
            "status": "captured",
            "amount": 21000,
            "currency": "INR",
        }
        replay = client.post(
            reverse("payments:verify"),
            {
                "razorpay_order_id": "order_rp_replay_2",
                "razorpay_payment_id": "pay_valid_1",
                "razorpay_signature": _sign_rp("order_rp_replay_2", "pay_valid_1"),
            },
        )
        assert replay.status_code == 400

    order2.refresh_from_db()
    assert order2.status == Order.Status.PENDING_PAYMENT
    assert order2.is_paid() is False


@pytest.mark.django_db
def test_missing_webhook_secret_fails_closed(client, seeded_cafe):
    order, _, _ = _make_order_with_payment(rp_order_id="order_rp_missing_sec")
    body = json.dumps(
        {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": "pay_missing_sec",
                        "order_id": "order_rp_missing_sec",
                        "amount": 21000,
                        "currency": "INR",
                        "status": "captured",
                    }
                }
            },
        }
    ).encode("utf-8")

    with override_settings(RAZORPAY_WEBHOOK_SECRET=""):
        resp = client.post(
            reverse("payments:webhook"),
            data=body,
            content_type="application/json",
            HTTP_X_RAZORPAY_SIGNATURE="",
        )
    assert resp.status_code == 400
    order.refresh_from_db()
    assert order.status == Order.Status.PENDING_PAYMENT


@pytest.mark.django_db
def test_paid_receipt_enforcement_and_idor_blocked(client, seeded_cafe):
    unpaid_order, _, unpaid_token = _make_order_with_payment(rp_order_id="order_rp_unpaid_rcpt")
    cancelled_order, _, cancelled_token = _make_order_with_payment(
        status=Order.Status.CANCELLED, rp_order_id="order_rp_cancel_rcpt"
    )
    expired_order, _, expired_token = _make_order_with_payment(
        status=Order.Status.EXPIRED, rp_order_id="order_rp_exp_rcpt"
    )

    for tok in (unpaid_token, cancelled_token, expired_token):
        track_resp = client.get(reverse("orders:track", kwargs={"token": tok}))
        assert track_resp.status_code == 200
        html = track_resp.content.decode("utf-8")
        assert "UNPAID — NOT A PAYMENT RECEIPT" in html
        assert "Print / Save Bill (PDF)" not in html
        assert "receipt-card" not in html
        assert "GST / Tax" not in html

        rcpt_resp = client.get(reverse("orders:receipt", kwargs={"token": tok}))
        assert rcpt_resp.status_code == 403

    # Unknown/forged token -> 404 (IDOR blocked)
    assert client.get(reverse("orders:receipt", kwargs={"token": "forged-token-xyz"})).status_code == 404

    # Unauthorized staff receipt endpoint blocked for anonymous user
    assert client.get(reverse("dashboard:order_receipt", kwargs={"order_code": unpaid_order.order_code})).status_code == 302

    # Once captured, paid receipt returns 200 with verified payment info
    process_verified_payment("order_rp_unpaid_rcpt", "pay_rcpt_ok", amount_paise=21000, currency="INR")
    paid_resp = client.get(reverse("orders:receipt", kwargs={"token": unpaid_token}))
    assert paid_resp.status_code == 200
    assert "pay_rcpt_ok" in paid_resp.content.decode("utf-8")


@pytest.mark.django_db
def test_pay_at_cafe_requires_explicit_staff_payment_record(client, seeded_cafe):
    order, _, token = _make_order_with_payment(
        status=Order.Status.CONFIRMED,
        payment_method=Order.PaymentMethod.PAY_AT_CAFE,
    )
    # Unpaid PAY_AT_CAFE order cannot be marked COMPLETED and must NOT yield a paid receipt
    order.transition_to(Order.Status.PREPARING)
    order.transition_to(Order.Status.READY)
    with pytest.raises(ValueError, match="unpaid"):
        order.transition_to(Order.Status.COMPLETED)

    assert order.is_paid() is False
    assert client.get(reverse("orders:receipt", kwargs={"token": token})).status_code == 403
    track_html = client.get(reverse("orders:track", kwargs={"token": token})).content.decode("utf-8")
    assert "UNPAID — NOT A PAYMENT RECEIPT" in track_html

    # Auditor cannot mark paid
    auditor = StaffUser.objects.create_user(username="auditor_pay", password="StrongPass!123", role=StaffUser.Role.AUDITOR, is_staff=True)
    client.force_login(auditor)
    s = client.session
    s["staff_session_version"] = auditor.session_version
    s["mfa_verified"] = True
    s.save()
    assert client.post(reverse("dashboard:order_mark_paid", kwargs={"order_code": order.order_code}), {"payment_method": "CASH"}).status_code == 403

    # Authorized order staff records explicit payment
    staff = StaffUser.objects.create_user(username="cashier_pay", password="StrongPass!123", role=StaffUser.Role.ORDER_STAFF, is_staff=True)
    client.force_login(staff)
    s = client.session
    s["staff_session_version"] = staff.session_version
    s["mfa_verified"] = True
    s.save()
    mark_resp = client.post(reverse("dashboard:order_mark_paid", kwargs={"order_code": order.order_code}), {"payment_method": "UPI_COUNTER"})
    assert mark_resp.status_code == 302
    order.refresh_from_db()
    order.transition_to(Order.Status.COMPLETED)

    order.refresh_from_db()
    assert order.is_paid() is True
    assert AuditLog.objects.filter(action="cafe_payment_recorded", target_id=order.order_code).exists()
    assert client.get(reverse("orders:receipt", kwargs={"token": token})).status_code == 200


@pytest.mark.django_db
def test_late_captured_payment_preserved_for_reconciliation(client, seeded_cafe):
    order, _, token = _make_order_with_payment(
        status=Order.Status.CANCELLED,
        rp_order_id="order_rp_late_cancel",
    )
    payment = process_verified_payment("order_rp_late_cancel", "pay_late_1", amount_paise=21000, currency="INR")
    order.refresh_from_db()
    payment.refresh_from_db()

    assert order.status == Order.Status.CANCELLED
    assert order.is_paid() is False
    assert payment.status == Payment.Status.CAPTURED
    assert payment.reconciliation_required is True
    assert SecurityEvent.objects.filter(event_type="payment_late_capture_reconciliation_required").exists()
    assert client.get(reverse("orders:receipt", kwargs={"token": token})).status_code == 403


@pytest.mark.django_db(transaction=True)
def test_concurrent_postgresql_payment_verification_idempotent(seeded_cafe):
    order, payment, _ = _make_order_with_payment(rp_order_id="order_rp_concurrent_1")
    sig = _sign_rp("order_rp_concurrent_1", "pay_concurrent_1")

    def attempt(_idx):
        close_old_connections()
        try:
            with patch("apps.payments.services.fetch_gateway_payment") as mock_fetch:
                mock_fetch.return_value = {
                    "id": "pay_concurrent_1",
                    "order_id": "order_rp_concurrent_1",
                    "status": "captured",
                    "amount": 21000,
                    "currency": "INR",
                }
                return verify_and_capture_callback("order_rp_concurrent_1", "pay_concurrent_1", sig)
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(attempt, range(4)))

    assert len(results) == 4
    order.refresh_from_db()
    payment.refresh_from_db()
    assert order.status == Order.Status.CONFIRMED
    assert payment.status == Payment.Status.CAPTURED
    assert Payment.objects.filter(order=order).count() == 1
    assert AuditLog.objects.filter(action="payment_captured", target_id=order.order_code).count() == 1


@pytest.mark.django_db
def test_checkout_dismissal_back_nav_and_test_mode_watermark(client, seeded_cafe):
    espresso = MenuItem.objects.get(slug="espresso")
    client.post(reverse("cart:add"), {"item_id": espresso.id, "quantity": 1})
    client.get(reverse("orders:checkout"))
    idem_key = client.session["checkout_idem_key_v1"]

    with patch("apps.payments.services.get_razorpay_client") as mock_rp:
        mock_rp.return_value.order.create.return_value = {"id": "order_rp_dismiss_1"}
        resp = client.post(
            reverse("orders:checkout"),
            {
                "idempotency_key": idem_key,
                "customer_name": "Dismiss Guest",
                "customer_contact": "9876543210",
                "order_type": Order.OrderType.PICKUP,
                "payment_method": Order.PaymentMethod.ONLINE,
            },
        )
    assert resp.status_code == 200
    assert "rzp-status-banner" in resp.content.decode("utf-8")

    # Order stays PENDING_PAYMENT after dismissal / back navigation; receipt is blocked (403)
    order = Order.objects.get(idempotency_key=idem_key)
    assert order.status == Order.Status.PENDING_PAYMENT
    assert order.is_paid() is False

    session_entry = client.session["checkout_orders_v1"][idem_key]
    token = session_entry["tracking_token"]
    assert client.get(reverse("orders:receipt", kwargs={"token": token})).status_code == 403

    # Back-navigation / retry payment reuses the exact same Order and Razorpay order
    with patch("apps.payments.services.get_razorpay_client") as mock_rp:
        retry_resp = client.post(
            reverse("orders:checkout"),
            {
                "idempotency_key": idem_key,
                "customer_name": "Dismiss Guest",
                "customer_contact": "9876543210",
                "order_type": Order.OrderType.PICKUP,
                "payment_method": Order.PaymentMethod.ONLINE,
            },
        )
    assert retry_resp.status_code == 200
    assert Order.objects.filter(idempotency_key=idem_key).count() == 1
    assert mock_rp.return_value.order.create.call_count == 0

    # Once verified in test mode (rzp_test_...), payment_mode=TEST is persisted and watermark stays even if keys later switch to rzp_live_
    with override_settings(RAZORPAY_KEY_ID="rzp_test_demo_key"):
        process_verified_payment("order_rp_dismiss_1", "pay_test_mode_1", amount_paise=order.total_paise, currency="INR")

    with override_settings(RAZORPAY_KEY_ID="rzp_live_demo_key"):
        rcpt_historical_test = client.get(reverse("orders:receipt", kwargs={"token": token}))
        assert rcpt_historical_test.status_code == 200
        assert "TEST MODE — NO REAL PAYMENT RECEIVED" in rcpt_historical_test.content.decode("utf-8")

    # Unknown historical payment also retains watermark (never classified as live)
    order_unk, _, tok_unk = _make_order_with_payment(rp_order_id="order_rp_unk_mode")
    with override_settings(RAZORPAY_KEY_ID=""):
        process_verified_payment("order_rp_unk_mode", "pay_unk_mode_1", amount_paise=order_unk.total_paise, currency="INR")
    with override_settings(RAZORPAY_KEY_ID="rzp_live_demo_key"):
        rcpt_unk = client.get(reverse("orders:receipt", kwargs={"token": tok_unk}))
        assert rcpt_unk.status_code == 200
        assert "TEST MODE — NO REAL PAYMENT RECEIVED" in rcpt_unk.content.decode("utf-8")

    # Explicit LIVE payment does not show test-mode watermark
    order_live, payment_live, tok_live = _make_order_with_payment(rp_order_id="order_rp_live_mode")
    payment_live.payment_mode = Payment.Mode.LIVE
    payment_live.save(update_fields=["payment_mode"])
    with override_settings(RAZORPAY_KEY_ID="rzp_live_demo_key"):
        process_verified_payment("order_rp_live_mode", "pay_live_mode_1", amount_paise=order_live.total_paise, currency="INR")
        rcpt_live = client.get(reverse("orders:receipt", kwargs={"token": tok_live}))
        assert rcpt_live.status_code == 200
        assert "TEST MODE — NO REAL PAYMENT RECEIVED" not in rcpt_live.content.decode("utf-8")


@pytest.mark.django_db
def test_duplicate_callback_idempotent_for_preparing_ready_completed_orders(client, seeded_cafe):
    order, _, _ = _make_order_with_payment(rp_order_id="order_rp_idemp_prog")
    process_verified_payment("order_rp_idemp_prog", "pay_idemp_prog", amount_paise=21000, currency="INR")
    order.refresh_from_db()
    order.transition_to(Order.Status.PREPARING)

    sig = _sign_rp("order_rp_idemp_prog", "pay_idemp_prog")
    with patch("apps.payments.services.fetch_gateway_payment") as mock_fetch:
        mock_fetch.return_value = {
            "id": "pay_idemp_prog",
            "order_id": "order_rp_idemp_prog",
            "status": "captured",
            "amount": 21000,
            "currency": "INR",
        }
        dup_resp = client.post(
            reverse("payments:verify"),
            {
                "razorpay_order_id": "order_rp_idemp_prog",
                "razorpay_payment_id": "pay_idemp_prog",
                "razorpay_signature": sig,
            },
        )
    assert dup_resp.status_code == 200
    assert dup_resp.json()["status"] == "verified"


@pytest.mark.django_db
def test_delayed_callback_on_cancelled_order_returns_409_and_blocks_receipt(client, seeded_cafe):
    order, _, token = _make_order_with_payment(
        status=Order.Status.CANCELLED,
        rp_order_id="order_rp_delayed_409",
    )
    sig = _sign_rp("order_rp_delayed_409", "pay_delayed_409")
    with patch("apps.payments.services.fetch_gateway_payment") as mock_fetch:
        mock_fetch.return_value = {
            "id": "pay_delayed_409",
            "order_id": "order_rp_delayed_409",
            "status": "captured",
            "amount": 21000,
            "currency": "INR",
        }
        resp = client.post(
            reverse("payments:verify"),
            {
                "razorpay_order_id": "order_rp_delayed_409",
                "razorpay_payment_id": "pay_delayed_409",
                "razorpay_signature": sig,
            },
        )
    assert resp.status_code == 409
    assert client.get(reverse("orders:receipt", kwargs={"token": token})).status_code == 403
