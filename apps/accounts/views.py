"""Staff authentication views with rate limiting, lockout, session rotation, and replay-safe TOTP MFA."""

import time

import pyotp
from django.conf import settings
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from apps.security.models import SecurityEvent
from apps.security.services import RateLimitBackendError, check_rate_limit, get_client_ip, log_security_event

from .forms import MfaReenrollForm, MfaVerifyForm, StaffLoginForm

User = get_user_model()
MFA_FRESH_AUTH_SECONDS = 600


@require_http_methods(["GET", "POST"])
def staff_login_view(request):
    if request.user.is_authenticated:
        if user_mfa_missing := (getattr(settings, "STAFF_MFA_REQUIRED", False) and not request.user.mfa_enabled):
            return redirect("accounts:mfa_setup")
        if not request.user.mfa_enabled or request.session.get("mfa_verified", False):
            return redirect("dashboard:index")

    form = StaffLoginForm(request.POST or None)
    error_message = ""

    if request.method == "POST":
        client_ip = get_client_ip(request)
        try:
            allowed, _ = check_rate_limit("staff_login", client_ip or "anon", limit=10, window_seconds=300)
        except RateLimitBackendError:
            return HttpResponse("Security rate-limiting service unavailable.", status=503)

        if not allowed:
            log_security_event("staff_login_rate_limited", severity=SecurityEvent.Severity.HIGH, request=request)
            return HttpResponse("Too many login attempts. Please try again later.", status=429)

        if form.is_valid():
            username = form.cleaned_data["username"].strip()
            password = form.cleaned_data["password"]

            candidate = User.objects.filter(username=username).first()
            if candidate and candidate.is_locked():
                log_security_event(
                    "staff_login_locked_account",
                    severity=SecurityEvent.Severity.WARNING,
                    request=request,
                    details={"username": username},
                )
                error_message = "Invalid credentials or account temporarily locked."
            else:
                user = authenticate(request, username=username, password=password)
                if user is not None and user.is_active and (user.is_staff or user.is_superuser):
                    user.reset_failed_logins()
                    login(request, user)
                    request.session.cycle_key()
                    now = int(time.time())
                    request.session["auth_login_ts"] = now
                    request.session["auth_last_seen_ts"] = now
                    request.session["staff_session_version"] = user.session_version
                    request.session["mfa_verified"] = not user.mfa_enabled
                    log_security_event(
                        "staff_login_success",
                        severity=SecurityEvent.Severity.INFO,
                        request=request,
                        details={"username": user.username, "role": user.role},
                    )
                    if user.mfa_enabled:
                        return redirect("accounts:mfa_verify")
                    if getattr(settings, "STAFF_MFA_REQUIRED", False):
                        return redirect("accounts:mfa_setup")
                    return redirect("dashboard:index")
                else:
                    if candidate:
                        candidate.record_failed_login()
                    log_security_event(
                        "staff_login_failed",
                        severity=SecurityEvent.Severity.WARNING,
                        request=request,
                        details={"username": username},
                    )
                    error_message = "Invalid credentials or account temporarily locked."
        else:
            error_message = "Please enter valid credentials."

    return render(request, "accounts/login.html", {"form": form, "error_message": error_message})


@login_required
@require_http_methods(["GET", "POST"])
def staff_mfa_view(request):
    user = request.user
    if not user.mfa_enabled:
        request.session["mfa_verified"] = True
        return redirect("dashboard:index")

    form = MfaVerifyForm(request.POST or None)
    error_message = ""

    if request.method == "POST":
        client_ip = get_client_ip(request)
        try:
            allowed_ip, _ = check_rate_limit("staff_mfa", f"{client_ip}:{user.pk}", limit=8, window_seconds=300)
            allowed_acct, _ = check_rate_limit("staff_mfa_account", str(user.pk), limit=10, window_seconds=900)
        except RateLimitBackendError:
            return HttpResponse("Security rate-limiting service unavailable.", status=503)

        if not allowed_ip or not allowed_acct:
            log_security_event(
                "staff_mfa_rate_limited",
                severity=SecurityEvent.Severity.HIGH,
                request=request,
                details={"scope": "account" if not allowed_acct else "ip_account"},
            )
            return HttpResponse("Too many verification attempts.", status=429)

        if form.is_valid():
            code = form.cleaned_data["code"].strip().replace(" ", "")
            verified = False
            used_recovery_code = False

            with transaction.atomic():
                locked_user = User.objects.select_for_update().get(pk=user.pk)
                secret = locked_user.get_mfa_secret()
                if secret:
                    totp = pyotp.TOTP(secret)
                    current_step = int(time.time() // 30)
                    for offset in (-1, 0, 1):
                        step = current_step + offset
                        if step <= locked_user.last_totp_step:
                            continue  # Prevent OTP replay!
                        if totp.verify(code, for_time=step * 30, valid_window=0):
                            locked_user.last_totp_step = step
                            locked_user.save(update_fields=["last_totp_step"])
                            verified = True
                            break

                if not verified and locked_user.consume_recovery_code(code):
                    verified = True
                    used_recovery_code = True
                    locked_user.revoke_sessions()
                    new_session_version = locked_user.session_version

            if verified:
                request.session.cycle_key()
                request.session["mfa_verified"] = True
                if used_recovery_code:
                    request.session["staff_session_version"] = new_session_version
                    log_security_event(
                        "staff_mfa_recovery_code_used",
                        severity=SecurityEvent.Severity.WARNING,
                        request=request,
                        details={"username": user.username},
                    )
                else:
                    log_security_event("staff_mfa_verified", request=request, details={"username": user.username})
                return redirect("dashboard:index")

            log_security_event(
                "staff_mfa_failed",
                severity=SecurityEvent.Severity.WARNING,
                request=request,
                details={"username": user.username},
            )
            error_message = "Invalid or already used verification code."

    return render(request, "accounts/mfa_verify.html", {"form": form, "error_message": error_message})


@login_required
@require_http_methods(["GET", "POST"])
def staff_mfa_setup_view(request):
    """Allow authenticated staff to enroll TOTP MFA; re-enrollment requires verified MFA and fresh password auth."""
    user = request.user
    if not user.is_active or (not user.is_staff and not user.is_superuser):
        return HttpResponse("Access denied.", status=403)

    if request.session.get("staff_session_version") != user.session_version:
        logout(request)
        log_security_event("staff_session_revoked_mismatch", request=request)
        return redirect("accounts:login")

    is_reenrollment = bool(user.mfa_enabled)
    if is_reenrollment:
        if not request.session.get("mfa_verified", False):
            log_security_event(
                "staff_mfa_reenroll_blocked_unverified",
                severity=SecurityEvent.Severity.HIGH,
                request=request,
                details={"username": user.username},
            )
            return redirect("accounts:mfa_verify")
        login_ts = request.session.get("auth_login_ts")
        if not login_ts or (int(time.time()) - int(login_ts) > MFA_FRESH_AUTH_SECONDS):
            log_security_event(
                "staff_mfa_reenroll_stale_auth",
                severity=SecurityEvent.Severity.WARNING,
                request=request,
                details={"username": user.username},
            )
            return HttpResponse(
                "Fresh authentication is required to change your authenticator. Please sign out and sign in again.",
                status=403,
            )

    error_message = ""
    recovery_codes = []
    pending_secret = request.session.get("pending_mfa_secret")
    if not pending_secret:
        pending_secret = pyotp.random_base32()
        request.session["pending_mfa_secret"] = pending_secret

    totp = pyotp.TOTP(pending_secret)
    provisioning_uri = totp.provisioning_uri(name=user.username, issuer_name="कॉफी Staff")
    form_cls = MfaReenrollForm if is_reenrollment else MfaVerifyForm
    form = form_cls(request.POST or None)

    if request.method == "POST":
        client_ip = get_client_ip(request)
        try:
            allowed_ip, _ = check_rate_limit("staff_mfa_setup", f"{client_ip}:{user.pk}", limit=8, window_seconds=300)
            allowed_acct, _ = check_rate_limit("staff_mfa_setup_account", str(user.pk), limit=10, window_seconds=900)
        except RateLimitBackendError:
            return HttpResponse("Security rate-limiting service unavailable.", status=503)

        if not allowed_ip or not allowed_acct:
            log_security_event("staff_mfa_setup_rate_limited", severity=SecurityEvent.Severity.HIGH, request=request)
            return HttpResponse("Too many verification attempts.", status=429)

        if form.is_valid():
            if is_reenrollment and not user.check_password(form.cleaned_data["current_password"]):
                log_security_event(
                    "staff_mfa_reenroll_bad_password",
                    severity=SecurityEvent.Severity.HIGH,
                    request=request,
                    details={"username": user.username},
                )
                error_message = "Current password verification failed."
            else:
                code = form.cleaned_data["code"].strip().replace(" ", "")
                if totp.verify(code, valid_window=1):
                    with transaction.atomic():
                        locked_user = User.objects.select_for_update().get(pk=user.pk)
                        locked_user.set_mfa_secret(pending_secret)
                        locked_user.mfa_enabled = True
                        locked_user.last_totp_step = int(time.time() // 30)
                        locked_user.save(update_fields=["mfa_secret_encrypted", "mfa_enabled", "last_totp_step"])
                        locked_user.revoke_sessions()
                        new_session_version = locked_user.session_version
                        recovery_codes = locked_user.generate_recovery_codes()

                    request.session.pop("pending_mfa_secret", None)
                    request.session.cycle_key()
                    now = int(time.time())
                    request.session["mfa_verified"] = True
                    request.session["staff_session_version"] = new_session_version
                    request.session["auth_login_ts"] = now
                    request.session["auth_last_seen_ts"] = now
                    log_security_event(
                        "staff_mfa_reenrolled" if is_reenrollment else "staff_mfa_enrolled",
                        severity=SecurityEvent.Severity.WARNING if is_reenrollment else SecurityEvent.Severity.INFO,
                        request=request,
                        details={"username": user.username},
                    )
                    return render(
                        request,
                        "accounts/mfa_setup.html",
                        {
                            "enrolled": True,
                            "recovery_codes": recovery_codes,
                            "is_reenrollment": is_reenrollment,
                            "form": MfaVerifyForm(),
                        },
                    )
                error_message = "Code did not match. Please check your authenticator app and try again."

    return render(
        request,
        "accounts/mfa_setup.html",
        {
            "enrolled": False,
            "is_reenrollment": is_reenrollment,
            "secret_key": pending_secret,
            "provisioning_uri": provisioning_uri,
            "form": form,
            "error_message": error_message,
        },
    )


@require_POST
def staff_logout_view(request):
    if request.user.is_authenticated:
        log_security_event("staff_logout", request=request, details={"username": request.user.username})
    logout(request)
    return redirect("core:home")
