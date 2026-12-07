"""Fail-closed RBAC, mandatory production MFA, and session_version enforcement."""

from functools import wraps

from django.conf import settings
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import redirect

from apps.security.models import SecurityEvent
from apps.security.services import log_security_event


def staff_mfa_required(view_func):
    """Ensure authenticated staff user is active, session_version matches, and MFA is verified."""

    @login_required
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        user = request.user
        if not user.is_active or (not user.is_staff and not user.is_superuser):
            logout(request)
            log_security_event(
                "non_staff_dashboard_attempt",
                severity=SecurityEvent.Severity.HIGH,
                request=request,
            )
            return HttpResponseForbidden("Access denied.")

        if request.session.get("staff_session_version") != user.session_version:
            logout(request)
            log_security_event("staff_session_revoked_mismatch", request=request)
            return redirect("accounts:login")

        mfa_mandatory = getattr(settings, "STAFF_MFA_REQUIRED", False)
        if mfa_mandatory and not user.mfa_enabled:
            log_security_event(
                "staff_mfa_not_enrolled",
                severity=SecurityEvent.Severity.WARNING,
                request=request,
                details={"username": user.username},
            )
            return HttpResponseForbidden("MFA enrollment is mandatory for staff access.")

        if user.mfa_enabled and not request.session.get("mfa_verified", False):
            return redirect("accounts:mfa_verify")

        return view_func(request, *args, **kwargs)

    return _wrapped


def require_role(*allowed_roles: str):
    """Enforce least-privilege RBAC on staff endpoints."""

    def decorator(view_func):
        @staff_mfa_required
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not request.user.has_role(*allowed_roles):
                log_security_event(
                    "rbac_permission_denied",
                    severity=SecurityEvent.Severity.WARNING,
                    request=request,
                    details={"required_roles": ",".join(allowed_roles), "user_role": request.user.role},
                )
                return HttpResponseForbidden("You do not have permission to perform this action.")
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator
