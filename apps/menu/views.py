"""Menu browsing, filtering, customization builder, and deterministic drink recommender."""

from django.db.models import Q
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET

from .models import Category, CustomizationGroup, MenuItem


@require_GET
def menu_list_view(request):
    categories = Category.objects.filter(is_active=True).order_by("display_order")
    items = MenuItem.objects.filter(category__is_active=True).select_related("category")

    q = (request.GET.get("q") or "").strip()[:80]
    category_slug = (request.GET.get("category") or "").strip()[:90]
    max_price_raw = (request.GET.get("max_price") or "").strip()
    diet = (request.GET.get("diet") or "").strip()

    if q:
        items = items.filter(Q(name__icontains=q) | Q(description__icontains=q))
    if category_slug:
        items = items.filter(category__slug=category_slug)
    if max_price_raw.isdigit():
        max_paise = min(int(max_price_raw), 10000) * 100
        items = items.filter(price_paise__lte=max_paise)
    if diet == "veg":
        items = items.filter(is_vegetarian=True)
    elif diet == "vegan":
        items = items.filter(is_vegan=True)
    elif diet == "gf":
        items = items.filter(is_gluten_free=True)

    specials = MenuItem.objects.filter(is_available=True, is_todays_special=True).select_related("category")[:4]

    return render(
        request,
        "menu/menu_list.html",
        {
            "categories": categories,
            "items": items.order_by("category__display_order", "display_order", "name"),
            "specials": specials,
            "filters": {
                "q": q,
                "category": category_slug,
                "max_price": max_price_raw,
                "diet": diet,
            },
        },
    )


@require_GET
def menu_detail_view(request, slug: str):
    item = get_object_or_404(MenuItem.objects.select_related("category"), slug=slug, category__is_active=True)
    customization_groups = []
    if item.is_customizable:
        customization_groups = CustomizationGroup.objects.prefetch_related("options").order_by("display_order")

    return render(
        request,
        "menu/menu_detail.html",
        {
            "item": item,
            "customization_groups": customization_groups,
        },
    )


@require_GET
def find_your_drink_view(request):
    """Deterministic local drink recommendation engine (zero external AI calls)."""
    temp = request.GET.get("temperature", "")
    caffeine = request.GET.get("caffeine", "")
    flavor = request.GET.get("flavor", "")
    sweetness = request.GET.get("sweetness", "")

    recommendations = []
    submitted = any([temp, caffeine, flavor, sweetness])

    if submitted:
        qs = MenuItem.objects.filter(
            is_available=True,
            category__slug__in=[
                "hot-coffee",
                "cold-coffee",
                "tea-and-non-coffee",
                "soft-drinks",
                "mocktails-and-refreshers",
                "shakes-and-smoothies",
            ],
        ).select_related("category")

        if temp in ("HOT", "COLD"):
            qs = qs.filter(temperature=temp)
        if caffeine == "yes":
            qs = qs.filter(has_caffeine=True)
        elif caffeine == "no":
            qs = qs.filter(has_caffeine=False)
        if flavor in ("CLASSIC", "CHOCOLATE", "FRUITY", "SPICED"):
            qs = qs.filter(flavor_profile=flavor)

        recommendations = list(qs[:6])
        if not recommendations:
            # Graceful fallback to featured drinks matching temperature
            fallback = MenuItem.objects.filter(is_available=True, is_featured=True)
            if temp in ("HOT", "COLD"):
                fallback = fallback.filter(temperature=temp)
            recommendations = list(fallback[:4])

    return render(
        request,
        "menu/find_your_drink.html",
        {
            "submitted": submitted,
            "recommendations": recommendations,
            "selected": {
                "temperature": temp,
                "caffeine": caffeine,
                "flavor": flavor,
                "sweetness": sweetness,
            },
        },
    )
