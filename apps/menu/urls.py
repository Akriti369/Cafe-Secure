from django.urls import path
from . import views

app_name = "menu"

urlpatterns = [
    path("", views.menu_list_view, name="list"),
    path("item/<slug:slug>/", views.menu_detail_view, name="detail"),
    path("find-your-drink/", views.find_your_drink_view, name="find_your_drink"),
]
