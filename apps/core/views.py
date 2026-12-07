"""Public editorial pages, configurable location/contact, policies, and minimal health endpoint."""

from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.menu.models import Category, MenuItem


@require_GET
def home_view(request):
    featured_items = (
        MenuItem.objects.filter(is_available=True, is_featured=True)
        .select_related("category")
        .order_by("display_order", "name")[:8]
    )
    categories = Category.objects.filter(is_active=True).order_by("display_order")
    return render(
        request,
        "core/home.html",
        {
            "featured_items": featured_items,
            "categories": categories,
        },
    )


@require_GET
def about_view(request):
    return render(request, "core/about.html")


@require_GET
def gallery_view(request):
    gallery_items = [
        {
            "title": "Warm Minimalist Counter",
            "category": "Café Interiors",
            "caption": "Hand-finished teakwood, soft cream plaster, and quiet morning light at 36 Mall.",
            "image": "images/gallery-interior.svg",
        },
        {
            "title": "Single-Origin Pour & Latte Art",
            "category": "Coffee Preparation",
            "caption": "Micro-foamed milk poured slowly over double ristretto espresso.",
            "image": "images/gallery-coffee.svg",
        },
        {
            "title": "Artisanal Bakery & Tiramisu",
            "category": "Desserts",
            "caption": "Small-batch pastries, espresso-soaked savoiardi, and warm chocolate brownies.",
            "image": "images/gallery-dessert.svg",
        },
        {
            "title": "Artisanal Flatbreads & Plates",
            "category": "Food Presentation",
            "caption": "Freshly baked sourdough flatbreads, pastas, and café plates made to share.",
            "image": "images/gallery-food.svg",
        },
        {
            "title": "Cold Brews, Coolers & Sodas",
            "category": "Cold Beverages",
            "caption": "Slow-steeped cold brew, botanical refreshers, and chilled Diet Coke.",
            "image": "images/gallery-cold.svg",
        },
        {
            "title": "The Quiet Corner",
            "category": "Seating Spaces",
            "caption": "Intimate two-tops and window booths designed for unhurried conversation.",
            "image": "images/gallery-seating.svg",
        },
    ]
    return render(request, "core/gallery.html", {"gallery_items": gallery_items})


@require_GET
def location_view(request):
    return render(request, "core/location.html")


@require_GET
def contact_view(request):
    return render(request, "core/contact.html")


@require_GET
def policy_view(request, policy_type: str):
    titles = {
        "privacy": "Privacy Policy",
        "terms": "Terms & Conditions",
        "refund": "Cancellation & Refund Policy",
    }
    title = titles.get(policy_type, "Policy")
    return render(request, "core/policy.html", {"policy_type": policy_type, "policy_title": title})


@require_GET
def health_view(request):
    """Minimal liveness endpoint returning no internal versions, secrets, or topology."""
    return JsonResponse({"status": "ok"})


def error_400_view(request, exception=None):
    return render(request, "errors/400.html", status=400)


def error_403_view(request, exception=None):
    return render(request, "errors/403.html", status=403)


def error_404_view(request, exception=None):
    return render(request, "errors/404.html", status=404)


def error_500_view(request):
    return render(request, "errors/500.html", status=500)
