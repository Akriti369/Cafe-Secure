"""Server-authoritative session cart service. Never trusts client-supplied prices."""

from decimal import Decimal
import hashlib
import json

from django.conf import settings

from apps.menu.models import CustomizationGroup, CustomizationOption, MenuItem

CART_SESSION_KEY = "coffee_cart_v1"


def _make_line_key(item_id: int, option_ids: list[int]) -> str:
    payload = json.dumps({"item_id": item_id, "options": sorted(option_ids)}, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def validate_and_resolve_options(item: MenuItem, raw_option_ids: list[int]) -> list[CustomizationOption]:
    """Validate selected customization options against DB availability and group cardinality."""
    if not item.is_customizable or not raw_option_ids:
        return []

    unique_ids = sorted({int(oid) for oid in raw_option_ids})
    options = list(
        CustomizationOption.objects.filter(id__in=unique_ids, is_available=True)
        .select_related("group")
        .order_by("group__display_order", "display_order")
    )
    if len(options) != len(unique_ids):
        raise ValueError("One or more selected customizations are invalid or unavailable.")

    single_groups_seen = set()
    for opt in options:
        if opt.group.selection_type == CustomizationGroup.SelectionType.SINGLE:
            if opt.group_id in single_groups_seen:
                raise ValueError(f"Only one option may be selected for {opt.group.name}.")
            single_groups_seen.add(opt.group_id)

    return options


def get_raw_cart(request) -> dict:
    cart = request.session.get(CART_SESSION_KEY)
    if not isinstance(cart, dict):
        return {}
    return cart


def add_to_cart(request, item_id: int, option_ids: list[int], quantity: int) -> dict:
    max_qty = getattr(settings, "MAX_LINE_QUANTITY", 20)
    max_items = getattr(settings, "MAX_ORDER_ITEMS", 50)

    if quantity < 1 or quantity > max_qty:
        raise ValueError(f"Quantity must be between 1 and {max_qty}.")

    item = MenuItem.objects.filter(id=item_id, is_available=True, category__is_active=True).first()
    if not item:
        raise ValueError("Selected menu item is unavailable.")

    options = validate_and_resolve_options(item, option_ids)
    validated_option_ids = [opt.id for opt in options]

    cart = dict(get_raw_cart(request))
    line_key = _make_line_key(item.id, validated_option_ids)

    existing_qty = cart.get(line_key, {}).get("quantity", 0)
    new_qty = existing_qty + quantity
    if new_qty > max_qty:
        raise ValueError(f"Maximum {max_qty} of the same item per order.")

    total_count = sum(v.get("quantity", 0) for k, v in cart.items() if k != line_key) + new_qty
    if total_count > max_items:
        raise ValueError(f"Maximum {max_items} total items per order.")

    cart[line_key] = {
        "item_id": item.id,
        "option_ids": validated_option_ids,
        "quantity": new_qty,
    }
    request.session[CART_SESSION_KEY] = cart
    request.session.modified = True
    return get_cart_summary(request)


def update_cart_line(request, line_key: str, quantity: int) -> dict:
    max_qty = getattr(settings, "MAX_LINE_QUANTITY", 20)
    max_items = getattr(settings, "MAX_ORDER_ITEMS", 50)
    cart = dict(get_raw_cart(request))

    if line_key not in cart:
        raise ValueError("Cart item not found.")

    if quantity <= 0:
        del cart[line_key]
    else:
        if quantity > max_qty:
            raise ValueError(f"Quantity cannot exceed {max_qty}.")
        total_count = sum(v.get("quantity", 0) for k, v in cart.items() if k != line_key) + quantity
        if total_count > max_items:
            raise ValueError(f"Maximum {max_items} total items per order.")
        cart[line_key]["quantity"] = quantity

    request.session[CART_SESSION_KEY] = cart
    request.session.modified = True
    return get_cart_summary(request)


def remove_cart_line(request, line_key: str) -> dict:
    cart = dict(get_raw_cart(request))
    if line_key in cart:
        del cart[line_key]
        request.session[CART_SESSION_KEY] = cart
        request.session.modified = True
    return get_cart_summary(request)


def clear_cart(request) -> None:
    if CART_SESSION_KEY in request.session:
        del request.session[CART_SESSION_KEY]
        request.session.modified = True


def get_cart_summary(request) -> dict:
    """Recompute all line subtotals, tax, and total from authoritative DB prices."""
    raw_cart = get_raw_cart(request)
    if not raw_cart:
        return {
            "lines": [],
            "item_count": 0,
            "subtotal_paise": 0,
            "tax_paise": 0,
            "total_paise": 0,
            "subtotal_rupees": Decimal("0.00"),
            "tax_rupees": Decimal("0.00"),
            "total_rupees": Decimal("0.00"),
        }

    item_ids = {entry["item_id"] for entry in raw_cart.values() if isinstance(entry, dict) and "item_id" in entry}
    option_ids = {
        oid
        for entry in raw_cart.values()
        if isinstance(entry, dict)
        for oid in entry.get("option_ids", [])
    }

    items_map = {
        item.id: item
        for item in MenuItem.objects.filter(id__in=item_ids, is_available=True, category__is_active=True)
    }
    options_map = {
        opt.id: opt
        for opt in CustomizationOption.objects.filter(id__in=option_ids, is_available=True).select_related("group")
    }

    lines = []
    subtotal_paise = 0
    item_count = 0

    for line_key, entry in raw_cart.items():
        if not isinstance(entry, dict):
            continue
        item = items_map.get(entry.get("item_id"))
        if not item:
            continue
        qty = int(entry.get("quantity", 0))
        if qty < 1 or qty > getattr(settings, "MAX_LINE_QUANTITY", 20):
            continue

        selected_options = [options_map[oid] for oid in entry.get("option_ids", []) if oid in options_map]
        options_delta = sum(opt.price_delta_paise for opt in selected_options)
        unit_paise = item.price_paise + options_delta
        line_total_paise = unit_paise * qty

        subtotal_paise += line_total_paise
        item_count += qty

        lines.append(
            {
                "line_key": line_key,
                "item": item,
                "item_id": item.id,
                "item_name": item.name,
                "options": selected_options,
                "option_ids": [o.id for o in selected_options],
                "option_labels": [f"{o.group.name}: {o.name}" for o in selected_options],
                "quantity": qty,
                "unit_paise": unit_paise,
                "unit_rupees": (Decimal(unit_paise) / Decimal("100")).quantize(Decimal("0.01")),
                "line_total_paise": line_total_paise,
                "line_total_rupees": (Decimal(line_total_paise) / Decimal("100")).quantize(Decimal("0.01")),
            }
        )

    tax_rate = getattr(settings, "TAX_RATE_PERCENT", 5)
    tax_paise = (subtotal_paise * tax_rate) // 100
    total_paise = subtotal_paise + tax_paise

    return {
        "lines": lines,
        "item_count": item_count,
        "subtotal_paise": subtotal_paise,
        "tax_paise": tax_paise,
        "total_paise": total_paise,
        "subtotal_rupees": (Decimal(subtotal_paise) / Decimal("100")).quantize(Decimal("0.01")),
        "tax_rupees": (Decimal(tax_paise) / Decimal("100")).quantize(Decimal("0.01")),
        "total_rupees": (Decimal(total_paise) / Decimal("100")).quantize(Decimal("0.01")),
    }
