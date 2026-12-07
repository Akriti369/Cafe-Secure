from django.urls import path
from . import views

app_name = "payments"

urlpatterns = [
    path("verify/", views.payment_verify_view, name="verify"),
    path("webhook/", views.payment_webhook_view, name="webhook"),
]
