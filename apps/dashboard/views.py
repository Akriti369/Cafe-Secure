"""Private staff dashboard views with strict RBAC, session revocation, and payment-safe transitions."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.decorators import require_role, staff_mfa_required
from apps.accounts.models import StaffUser
from apps.menu.models import MenuItem
from apps.orders.models import Order
from apps.payments.models import Payment
from apps.payments.services import PaymentVerificationError, issue_refund, record_cafe_payment
from apps.reservations.models import CafeTable, Reservation
from apps.reservations.qr import generate_qr_data_uri
from apps.reservations.services import ReservationError, staff_transition_reservation
from apps.security.models import AuditLog, SecurityEvent
from apps.security.services import log_audit_event

Role = StaffUser.Role


@staff_mfa_required
@require_GET
def dashboard_index_view(request):
    user = request.user
    can_view_orders = user.has_role(Role.SUPER_ADMIN, Role.MANAGER, Role.ORDER_STAFF, Role.AUDITOR)
    can_view_reservations = user.has_role(Role.SUPER_ADMIN, Role.MANAGER, Role.RESERVATION_STAFF, Role.AUDITOR)

    total_orders = Order.objects.count() if can_view_orders else None
    confirmed_revenue_rupees = None
    recent_orders = Order.objects.order_by("-created_at")[:8] if can_view_orders else []
    if can_view_orders:
        confirmed_revenue_paise = (
            Payment.objects.filter(
                status=Payment.Status.CAPTURED,
                order__status__in=[
                    Order.Status.CONFIRMED,
                    Order.Status.PREPARING,
                    Order.Status.READY,
                    Order.Status.COMPLETED,
                ],
            )
            .aggregate(total=Sum("amount_paise"))
            .get("total")
            or 0
        )
        confirmed_revenue_rupees = (Decimal(confirmed_revenue_paise) / Decimal("100")).quantize(Decimal("0.01"))

    active_reservations = (
        Reservation.objects.filter(status__in=[Reservation.Status.PENDING, Reservation.Status.CONFIRMED]).count()
        if can_view_reservations
        else None
    )
    recent_reservations = (
        Reservation.objects.select_related("table").order_by("-created_at")[:8] if can_view_reservations else []
    )

    return render(
        request,
        "dashboard/index.html",
        {
            "can_view_orders": can_view_orders,
            "can_view_reservations": can_view_reservations,
            "total_orders": total_orders,
            "confirmed_revenue_rupees": confirmed_revenue_rupees,
            "active_reservations": active_reservations,
            "recent_orders": recent_orders,
            "recent_reservations": recent_reservations,
        },
    )


@require_role(Role.SUPER_ADMIN, Role.MANAGER, Role.ORDER_STAFF, Role.AUDITOR)
@require_GET
def orders_list_view(request):
    orders = Order.objects.select_related("payment").prefetch_related("items").order_by("-created_at")[:100]
    return render(request, "dashboard/orders.html", {"orders": orders})


@require_role(Role.SUPER_ADMIN, Role.MANAGER, Role.ORDER_STAFF)
@require_POST
def order_update_status_view(request, order_code: str):
    new_status = (request.POST.get("status") or "").strip()
    try:
        with transaction.atomic():
            order = get_object_or_404(Order.objects.select_for_update(), order_code=order_code)
            before = {"status": order.status}
            order.transition_to(new_status)
            log_audit_event(
                actor=request.user,
                action="order_status_updated",
                target_type="Order",
                target_id=order.order_code,
                before_state=before,
                after_state={"status": order.status},
                request=request,
            )
        messages.success(request, f"Order {order.order_code} updated to {order.get_status_display()}.")
    except ValueError as exc:
        messages.error(request, str(exc))
    return redirect("dashboard:orders")


@require_role(Role.SUPER_ADMIN, Role.MANAGER)
@require_POST
def order_refund_view(request, order_code: str):
    order = get_object_or_404(Order, order_code=order_code)
    try:
        issue_refund(order, actor=request.user, request=request)
        messages.success(request, f"Refund issued for order {order.order_code}.")
    except PaymentVerificationError as exc:
        messages.error(request, str(exc))
    return redirect("dashboard:orders")


@require_role(Role.SUPER_ADMIN, Role.MANAGER, Role.ORDER_STAFF)
@require_POST
def order_mark_paid_view(request, order_code: str):
    order = get_object_or_404(Order, order_code=order_code)
    method = (request.POST.get("payment_method") or Payment.Method.CASH).strip()
    try:
        record_cafe_payment(order, actor=request.user, method=method, request=request)
        messages.success(request, f"Payment recorded for order {order.order_code}.")
    except PaymentVerificationError as exc:
        messages.error(request, str(exc))
    return redirect("dashboard:orders")


@require_role(Role.SUPER_ADMIN, Role.MANAGER, Role.ORDER_STAFF, Role.AUDITOR)
@require_GET
def order_staff_receipt_view(request, order_code: str):
    order = get_object_or_404(Order.objects.select_related("payment").prefetch_related("items"), order_code=order_code)
    if not order.is_paid():
        return HttpResponse(
            "Payment verification required. Paid receipt is unavailable for unpaid, cancelled, or expired orders.",
            status=403,
        )
    payment = getattr(order, "payment", None)
    is_test_mode = bool(
        payment
        and payment.payment_method == Payment.Method.RAZORPAY
        and payment.payment_mode != Payment.Mode.LIVE
    )
    return render(
        request,
        "orders/paid_receipt.html",
        {"order": order, "payment": payment, "is_test_mode_payment": is_test_mode, "staff_view": True},
    )


@require_role(Role.SUPER_ADMIN, Role.MANAGER, Role.RESERVATION_STAFF, Role.AUDITOR)
@require_GET
def reservations_list_view(request):
    reservations = Reservation.objects.select_related("table").order_by("-reservation_date", "time_slot")[:100]
    res_stats = Reservation.objects.values("status").annotate(count=Count("id"))
    tables = CafeTable.objects.filter(is_active=True).order_by("table_number")[:4]
    table_qr_cards = []
    for tbl in tables:
        booking_url = request.build_absolute_uri(f"/reservations/?table={tbl.table_number}")
        table_qr_cards.append(
            {
                "table": tbl,
                "booking_url": booking_url,
                "qr_uri": generate_qr_data_uri(booking_url),
            }
        )
    return render(
        request,
        "dashboard/reservations.html",
        {"reservations": reservations, "res_stats": res_stats, "table_qr_cards": table_qr_cards},
    )


@require_role(Role.SUPER_ADMIN, Role.MANAGER, Role.RESERVATION_STAFF)
@require_POST
def reservation_update_status_view(request, reservation_code: str):
    new_status = (request.POST.get("status") or "").strip()
    try:
        reservation = staff_transition_reservation(reservation_code, new_status)
        log_audit_event(
            actor=request.user,
            action="reservation_status_updated",
            target_type="Reservation",
            target_id=reservation.reservation_code,
            after_state={"status": reservation.status},
            request=request,
        )
        messages.success(request, f"Reservation {reservation.reservation_code} updated.")
    except (ReservationError, ValueError, Reservation.DoesNotExist) as exc:
        messages.error(request, str(exc))
    return redirect("dashboard:reservations")


@require_role(Role.SUPER_ADMIN, Role.MANAGER, Role.AUDITOR)
@require_GET
def menu_manage_view(request):
    items = MenuItem.objects.select_related("category").order_by("category__display_order", "display_order", "name")
    return render(request, "dashboard/menu.html", {"items": items})


@require_role(Role.SUPER_ADMIN, Role.MANAGER)
@require_POST
def menu_update_item_view(request, item_id: int):
    item = get_object_or_404(MenuItem, id=item_id)
    before = {"price_paise": item.price_paise, "is_available": item.is_available}

    price_rupees_raw = (request.POST.get("price_rupees") or "").strip()
    is_available = request.POST.get("is_available") == "on"

    try:
        dec_price = Decimal(price_rupees_raw)
        if not dec_price.is_finite():
            raise ValueError("Enter a valid finite price.")
        if dec_price.as_tuple().exponent < -2:
            raise ValueError("Price may have at most 2 decimal places.")
        price_val = int((dec_price * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        if price_val < 100 or price_val > 1000000:
            raise ValueError("Price must be between ₹1 and ₹10,000.")
    except (InvalidOperation, ValueError) as exc:
        messages.error(request, str(exc) if isinstance(exc, ValueError) else "Enter a valid numeric price.")
        return redirect("dashboard:menu")

    item.price_paise = price_val
    item.is_available = is_available
    item.save(update_fields=["price_paise", "is_available", "updated_at"])

    log_audit_event(
        actor=request.user,
        action="menu_item_updated",
        target_type="MenuItem",
        target_id=str(item.id),
        before_state=before,
        after_state={"price_paise": item.price_paise, "is_available": item.is_available},
        request=request,
    )
    messages.success(request, f"Updated {item.name}.")
    return redirect("dashboard:menu")


@require_role(Role.SUPER_ADMIN, Role.MANAGER, Role.AUDITOR)
@require_GET
def security_logs_view(request):
    events = SecurityEvent.objects.order_by("-created_at")[:100]
    audits = AuditLog.objects.order_by("-created_at")[:100]
    return render(request, "dashboard/security_logs.html", {"events": events, "audits": audits})


@require_role(Role.SUPER_ADMIN)
@require_GET
def staff_manage_view(request):
    staff_users = StaffUser.objects.order_by("username")
    return render(request, "dashboard/staff.html", {"staff_users": staff_users, "roles": Role.choices})


@require_role(Role.SUPER_ADMIN)
@require_POST
def staff_update_role_view(request, user_id: int):
    target_user = get_object_or_404(StaffUser, id=user_id)
    new_role = (request.POST.get("role") or "").strip()
    if new_role not in dict(Role.choices):
        messages.error(request, "Invalid role.")
        return redirect("dashboard:staff")

    before = {"role": target_user.role}
    target_user.role = new_role
    target_user.save(update_fields=["role"])
    target_user.revoke_sessions()  # Immediately revoke active sessions on role change!

    log_audit_event(
        actor=request.user,
        action="staff_role_updated",
        target_type="StaffUser",
        target_id=target_user.username,
        before_state=before,
        after_state={"role": target_user.role},
        request=request,
    )
    messages.success(request, f"Updated role for {target_user.username} and revoked active sessions.")
    return redirect("dashboard:staff")
