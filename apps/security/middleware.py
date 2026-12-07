"""Security middleware: correlation IDs, strict CSP/headers, Cloudflare Access JWT, and staff sessions."""

import secrets
import time

from django.conf import settings
from django.contrib.auth import logout
from django.http import HttpResponseForbidden

from .models import SecurityEvent
from .services import log_security_event, verify_cloudflare_access_jwt


class CorrelationIdMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.correlation_id = secrets.token_hex(12)
        request.csp_nonce = secrets.token_urlsafe(16)
        response = self.get_response(request)
        response["X-Correlation-ID"] = request.correlation_id
        return response


class SecurityHeadersMiddleware:
    PRIVATE_PATH_PREFIXES = (
        "/staff/",
        "/orders/",
        "/reservations/status/",
        "/reservations/cancel/",
        "/cart/",
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        csp = (
            "default-src 'self'; "
            "object-src 'none'; "
            "base-uri 'none'; "
            "frame-ancestors 'none'; "
            "script-src 'self' https://checkout.razorpay.com https://challenges.cloudflare.com; "
            "style-src 'self'; "
            "img-src 'self' data: https://*.razorpay.com; "
            "font-src 'self'; "
            "connect-src 'self' https://api.razorpay.com https://lumberjack.razorpay.com https://challenges.cloudflare.com; "
            "frame-src https://api.razorpay.com https://checkout.razorpay.com https://challenges.cloudflare.com; "
            "form-action 'self';"
        )
        response["Content-Security-Policy"] = csp
        response["X-Content-Type-Options"] = "nosniff"
        response["X-Frame-Options"] = "DENY"
        response["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response["Permissions-Policy"] = (
            "geolocation=(), microphone=(), camera=(), usb=(), magnetometer=(), gyroscope=()"
        )
        response["Cross-Origin-Opener-Policy"] = "same-origin-allow-popups"
        response["Cross-Origin-Resource-Policy"] = "same-origin"

        if any(request.path.startswith(prefix) for prefix in self.PRIVATE_PATH_PREFIXES):
            response["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
            response["Pragma"] = "no-cache"

        return response


class StaffSessionSecurityMiddleware:
    """Enforce staff hostname isolation, cryptographic Cloudflare Access JWT verification, and session timeouts."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith("/staff/"):
            allowed_staff_hosts = getattr(settings, "STAFF_ALLOWED_HOSTS", [])
            if allowed_staff_hosts:
                host = request.get_host().split(":")[0].lower()
                if host not in [h.lower() for h in allowed_staff_hosts]:
                    log_security_event(
                        "staff_host_blocked",
                        severity=SecurityEvent.Severity.HIGH,
                        request=request,
                        details={"host": host},
                    )
                    return HttpResponseForbidden("Access denied.")

            if getattr(settings, "CF_ACCESS_ENABLED", False):
                cf_jwt = request.META.get("HTTP_CF_ACCESS_JWT_ASSERTION", "")
                claims = verify_cloudflare_access_jwt(cf_jwt)
                if not claims:
                    log_security_event(
                        "cf_access_invalid_jwt",
                        severity=SecurityEvent.Severity.HIGH,
                        request=request,
                    )
                    return HttpResponseForbidden("Valid Cloudflare Access verification required.")
                request.cf_access_claims = claims

        if getattr(request, "user", None) and request.user.is_authenticated:
            now = int(time.time())
            login_ts = request.session.get("auth_login_ts")
            last_seen_ts = request.session.get("auth_last_seen_ts")
            idle_limit = getattr(settings, "SESSION_IDLE_TIMEOUT_SECONDS", 1800)
            abs_limit = getattr(settings, "SESSION_ABSOLUTE_TIMEOUT_SECONDS", 28800)

            if login_ts and (now - int(login_ts) > abs_limit):
                logout(request)
                log_security_event("staff_session_absolute_expired", request=request)
            elif last_seen_ts and (now - int(last_seen_ts) > idle_limit):
                logout(request)
                log_security_event("staff_session_idle_expired", request=request)
            else:
                request.session["auth_last_seen_ts"] = now

        return self.get_response(request)
