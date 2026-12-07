"""Context processors exposing configurable café metadata and Turnstile site key."""

from django.conf import settings


def cafe_config(request):
    return {
        "CAFE": settings.CAFE_CONFIG,
        "TURNSTILE_ENABLED": settings.TURNSTILE_ENABLED,
        "TURNSTILE_SITE_KEY": settings.TURNSTILE_SITE_KEY,
        "CSP_NONCE": getattr(request, "csp_nonce", ""),
    }
