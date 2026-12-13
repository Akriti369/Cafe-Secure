from django.urls import path
from . import views

app_name = "reservations"

urlpatterns = [
    path("", views.reservation_home_view, name="home"),
    path("slots/", views.reservation_slots_api, name="slots_api"),
    path("status/<str:token>/", views.reservation_status_view, name="status"),
    path("cancel/<str:token>/", views.reservation_cancel_view, name="cancel"),
    path("otp/send/", views.reservation_otp_send_view, name="otp_send"),
    path("otp/verify/", views.reservation_otp_verify_view, name="otp_verify"),
]
