from django.urls import path
from . import views

app_name = "accounts"

urlpatterns = [
    path("login/", views.staff_login_view, name="login"),
    path("mfa/", views.staff_mfa_view, name="mfa_verify"),
    path("mfa/setup/", views.staff_mfa_setup_view, name="mfa_setup"),
    path("logout/", views.staff_logout_view, name="logout"),
]
