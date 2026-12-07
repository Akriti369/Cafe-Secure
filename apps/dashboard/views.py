"""Private staff dashboard views with strict RBAC, session revocation, and payment-safe transitions."""

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.decorators import require_role, staff_mfa_required
from apps.accounts.models import StaffUser
from apps.menu.models import MenuItem
from apps.orders.models import Order
from apps.payments.services import PaymentVerificationError, issue_refund
from apps.reservations.models import Reservation
from apps.reservations.services import ReservationError, staff_transition_reservation
from apps.security.models import AuditLog, SecurityEvent
from apps.security.services import log_audit_event

Role = StaffUser.Role


@staff_mfa_required
@require_GET
def dashboard_index_view(request):
    total_orders = Order.objects.count()
    confirmed_revenue_paise = (
        Order.objects.exclude(status__in=[Order.Status.PENDING_PAYMENT, Order.Status.CANCELLED, Order.Status.EXPIRED])
        .aggregate(total=Sum("total_paise"))
        .get("total")
        or 0
    )
    active_reservations = Reservation.objects.filter(
        status__in=[Reservation.Status.PENDING, Reservation.Status.CONFIRMED]
    ).count()
    recent_orders = Order.objects.order_by("-created_at")[:8]
    recent_reservations = Reservation.objects.select_related("table").order_by("-created_at")[:8]

    return render(
        request,
        "dashboard/index.html",
        {
            "total_orders": total_orders,
            "confirmed_revenue_rupees": confirmed_revenue_paise / 100.0,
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


@require_role(Role.SUPER_ADMIN, Role.MANAGER, Role.RESERVATION_STAFF, Role.AUDITOR)
@require_GET
def reservations_list_view(request):
    reservations = Reservation.objects.select_related("table").order_by("-reservation_date", "time_slot")[:100]
    res_stats = Reservation.objects.values("status").annotate(count=Count("id"))
    return render(
        request,
        "dashboard/reservations.html",
        {"reservations": reservations, "res_stats": res_stats},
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
        price_val = int(float(price_rupees_raw) * 100)
        if price_val < 100 or price_val > 1000000:
            raise ValueError("Price must be between ₹1 and ₹10,000.")
    except ValueError as exc:
        messages.error(request, str(exc))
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
