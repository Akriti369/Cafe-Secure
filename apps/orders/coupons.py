"""Server-authoritative coupon validation and discount calculation. Never exposed to client JS."""

import hmac
import re

from django.conf import settings

_COUPON_FORMAT_RE = re.compile(r"^[A-Z0-9]{2,24}$")

# Strictly server-side coupon table (code -> integer percentage off).
_COUPON_PERCENTAGES: dict[str, int] = {
    "SALMAN20": 20,
    "GU10": 10,
}


class CouponError(ValueError):
    """Raised when a submitted coupon code is invalid or inapplicable."""


def resolve_coupon(raw_code: str) -> tuple[str, int]:
    """
    Validate and resolve a coupon code strictly server-side in constant time.
    Returns (canonical_code, discount_percent). Empty input returns ("", 0).
    """
    code = (raw_code or "").strip().upper()
    if not code:
        return "", 0

    if not _COUPON_FORMAT_RE.match(code):
        raise CouponError("Invalid coupon code.")

    matched_code = ""
    matched_pct = 0
    for valid_code, pct in _COUPON_PERCENTAGES.items():
        if hmac.compare_digest(code, valid_code):
            matched_code = valid_code
            matched_pct = pct

    if not matched_code:
        raise CouponError("Invalid coupon code.")

    return matched_code, matched_pct


def calculate_order_totals(subtotal_paise: int, raw_coupon_code: str = "") -> dict:
    """Compute server-authoritative discount, GST, and total in integer paise."""
    coupon_code, discount_pct = resolve_coupon(raw_coupon_code)
    discount_paise = (subtotal_paise * discount_pct) // 100 if discount_pct else 0
    discounted_subtotal = subtotal_paise - discount_paise

    tax_rate = getattr(settings, "TAX_RATE_PERCENT", 5)
    tax_paise = (discounted_subtotal * tax_rate) // 100
    total_paise = discounted_subtotal + tax_paise

    if total_paise < 100:
        raise CouponError("Order total after discount must be at least ₹1.00.")

    return {
        "coupon_code": coupon_code,
        "discount_percent": discount_pct,
        "discount_paise": discount_paise,
        "tax_paise": tax_paise,
        "total_paise": total_paise,
    }
