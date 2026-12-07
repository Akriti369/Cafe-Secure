from django.urls import path
from . import views

app_name = "core"

urlpatterns = [
    path("", views.home_view, name="home"),
    path("about/", views.about_view, name="about"),
    path("gallery/", views.gallery_view, name="gallery"),
    path("location/", views.location_view, name="location"),
    path("contact/", views.contact_view, name="contact"),
    path("policies/privacy/", views.policy_view, {"policy_type": "privacy"}, name="privacy"),
    path("policies/terms/", views.policy_view, {"policy_type": "terms"}, name="terms"),
    path("policies/refund/", views.policy_view, {"policy_type": "refund"}, name="refund"),
    path("health/", views.health_view, name="health"),
]
