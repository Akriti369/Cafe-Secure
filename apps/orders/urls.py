from django.urls import path
from . import views

app_name = "orders"

urlpatterns = [
    path("checkout/", views.checkout_view, name="checkout"),
    path("track/<str:token>/", views.order_track_view, name="track"),
    path("receipt/<str:token>/", views.order_paid_receipt_view, name="receipt"),
]
