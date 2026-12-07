"""Root URL configuration for कॉफी — Brewed for the pause."""

from django.urls import include, path

urlpatterns = [
    path("", include("apps.core.urls")),
    path("menu/", include("apps.menu.urls")),
    path("cart/", include("apps.cart.urls")),
    path("orders/", include("apps.orders.urls")),
    path("payments/", include("apps.payments.urls")),
    path("reservations/", include("apps.reservations.urls")),
    path("staff/", include("apps.accounts.urls")),
    path("staff/dashboard/", include("apps.dashboard.urls")),
]

handler400 = "apps.core.views.error_400_view"
handler403 = "apps.core.views.error_403_view"
handler404 = "apps.core.views.error_404_view"
handler500 = "apps.core.views.error_500_view"
