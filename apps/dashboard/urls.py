from django.urls import path
from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.dashboard_index_view, name="index"),
    path("orders/", views.orders_list_view, name="orders"),
    path("orders/<str:order_code>/status/", views.order_update_status_view, name="order_status"),
    path("orders/<str:order_code>/mark-paid/", views.order_mark_paid_view, name="order_mark_paid"),
    path("orders/<str:order_code>/receipt/", views.order_staff_receipt_view, name="order_receipt"),
    path("orders/<str:order_code>/refund/", views.order_refund_view, name="order_refund"),
    path("reservations/", views.reservations_list_view, name="reservations"),
    path("reservations/<str:reservation_code>/status/", views.reservation_update_status_view, name="reservation_status"),
    path("menu/", views.menu_manage_view, name="menu"),
    path("menu/<int:item_id>/update/", views.menu_update_item_view, name="menu_update"),
    path("security/", views.security_logs_view, name="security_logs"),
    path("staff/", views.staff_manage_view, name="staff"),
    path("staff/<int:user_id>/role/", views.staff_update_role_view, name="staff_role"),
]
