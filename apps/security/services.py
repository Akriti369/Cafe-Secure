"""Core security utilities: tokens, fail-closed Redis rate limiting, Turnstile, Cloudflare JWT, and logging."""

import hashlib
import hmac
import ipaddress
import logging
import re
import secrets
import time
from typing import Any

import jwt
from jwt import PyJWKClient
import requests
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from .models import AuditLog, SecurityEvent

security_logger = logging.getLogger("coffee.security")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_JWKS_CLIENTS: dict[str, PyJWKClient] = {}


class RateLimitBackendError(Exception):
    """Raised when SECURITY_FAIL_CLOSED=True and Redis rate-limit backend is unavailable."""


def sanitize_log_value(value: Any, max_len: int = 200) -> str:
    """Strip control characters and newlines to prevent log injection."""
    text = _CONTROL_CHAR_RE.sub(" ", str(value or ""))
    return text[:max_len]


def hash_ip(ip_address: str) -> str:
    if not ip_address:
        return ""
    key = settings.SECRET_KEY.encode("utf-8")
    return hmac.new(key, ip_address.encode("utf-8"), hashlib.sha256).hexdigest()[:32]


def _is_trusted_proxy(remote_addr: str) -> bool:
    if not remote_addr:
        return False
    try:
        addr = ipaddress.ip_address(remote_addr)
    except ValueError:
        return False
    for cidr in getattr(settings, "TRUSTED_PROXY_IPS", []):
        try:
            if addr in ipaddress.ip_network(cidr, strict=False):
                return True
        except ValueError:
            continue
    return False


_PHONE_NORMALIZED_RE = re.compile(r"^\+?[1-9][0-9]{7,14}$")
_IN_MOBILE_10_RE = re.compile(r"^[6-9][0-9]{9}$")


def normalize_and_validate_contact(raw_value: str) -> str:
    """Validate and canonically normalize customer email (lowercase) or phone number (E.164-compatible)."""
    value = (raw_value or "").strip()
    if not value:
        raise ValidationError("Enter a valid phone number or email address.")

    if "@" in value:
        email = value.lower()
        validate_email(email)
        return email

    compact = re.sub(r"[\s\-().]+", "", value)
    if compact.startswith("00"):
        compact = "+" + compact[2:]

    # Canonicalize equivalent Indian mobile formats to +91XXXXXXXXXX
    if _IN_MOBILE_10_RE.match(compact):
        return f"+91{compact}"
    if len(compact) == 11 and compact.startswith("0") and _IN_MOBILE_10_RE.match(compact[1:]):
        return f"+91{compact[1:]}"
    if len(compact) == 12 and compact.startswith("91") and _IN_MOBILE_10_RE.match(compact[2:]):
        return f"+{compact}"

    if not _PHONE_NORMALIZED_RE.match(compact):
        raise ValidationError("Enter a valid phone number (8-15 digits) or email address.")
    return compact


def get_client_ip(request) -> str:
    """Only trust proxy headers (Cloudflare / Vercel) when REMOTE_ADDR is in TRUSTED_PROXY_IPS."""
    remote_addr = (request.META.get("REMOTE_ADDR") or "").strip()[:45]
    if _is_trusted_proxy(remote_addr):
        header_candidates = []
        if getattr(settings, "CF_ACCESS_ENABLED", False) or getattr(settings, "TRUST_CF_CONNECTING_IP", False):
            header_candidates.append(request.META.get("HTTP_CF_CONNECTING_IP"))
        if getattr(settings, "IS_VERCEL", False):
            vercel_xff = request.META.get("HTTP_X_VERCEL_FORWARDED_FOR") or ""
            header_candidates.append(vercel_xff.split(",")[0] if vercel_xff else "")
            header_candidates.append(request.META.get("HTTP_X_REAL_IP"))
        for candidate in header_candidates:
            ip_str = (candidate or "").strip()
            if ip_str:
                try:
                    ipaddress.ip_address(ip_str)
                    return ip_str[:45]
                except ValueError:
                    continue
    return remote_addr


def generate_scoped_token() -> tuple[str, str]:
    raw_token = secrets.token_urlsafe(32)
    return raw_token, hash_token(raw_token)


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def check_rate_limit(scope: str, identifier: str, limit: int, window_seconds: int) -> tuple[bool, int]:
    """
    Atomic Redis rate limiter. Fails closed (raises RateLimitBackendError) when
    SECURITY_FAIL_CLOSED=True and Redis is unavailable.
    """
    bucket = int(time.time() // window_seconds)
    cache_key = f"rl:{scope}:{hash_ip(identifier)}:{bucket}"

    redis_url = getattr(settings, "REDIS_URL", "")
    fail_closed = getattr(settings, "SECURITY_FAIL_CLOSED", False)

    if redis_url:
        try:
            import redis

            client = redis.from_url(redis_url, socket_connect_timeout=1, socket_timeout=1)
            pipe = client.pipeline()
            pipe.incr(cache_key)
            pipe.expire(cache_key, window_seconds + 5)
            count, _ = pipe.execute()
            allowed = int(count) <= limit
            remaining = max(0, limit - int(count))
            return allowed, remaining
        except Exception as exc:
            if fail_closed:
                raise RateLimitBackendError("Redis rate-limiting backend unavailable.") from exc
    elif fail_closed:
        raise RateLimitBackendError("Redis URL not configured while SECURITY_FAIL_CLOSED=True.")

    current = cache.get(cache_key, 0)
    new_count = current + 1
    cache.set(cache_key, new_count, timeout=window_seconds + 5)
    return new_count <= limit, max(0, limit - new_count)


def verify_turnstile(token: str, remote_ip: str = "", expected_action: str = "", request=None) -> bool:
    """
    Verify Cloudflare Turnstile token server-side, including hostname and action checks.
    Fails closed when TURNSTILE_ENABLED=True.
    """
    if not getattr(settings, "TURNSTILE_ENABLED", False):
        return True

    secret = getattr(settings, "TURNSTILE_SECRET_KEY", "")
    if not secret or not token:
        log_security_event(
            "turnstile_verify_reason",
            severity=SecurityEvent.Severity.WARNING,
            request=request,
            details={"reason": "missing_secret" if not secret else "missing_token", "expected_action": expected_action},
        )
        return False

    try:
        resp = requests.post(
            "https://challenges.cloudflare.com/turnstile/v0/siteverify",
            data={"secret": secret, "response": token, "remoteip": remote_ip},
            timeout=5,
        )
        data = resp.json()
    except Exception as exc:
        log_security_event(
            "turnstile_verify_reason",
            severity=SecurityEvent.Severity.WARNING,
            request=request,
            details={"reason": "request_error", "error_type": type(exc).__name__},
        )
        return False

    if not data.get("success", False):
        error_codes = data.get("error-codes") or []
        log_security_event(
            "turnstile_verify_reason",
            severity=SecurityEvent.Severity.WARNING,
            request=request,
            details={"reason": "siteverify_failed", "error_codes": ",".join(str(c) for c in error_codes[:5])},
        )
        return False

    expected_hosts = [h.lower() for h in getattr(settings, "TURNSTILE_EXPECTED_HOSTNAMES", [])]
    returned_host = (data.get("hostname") or "").strip().lower()
    if expected_hosts:
        if returned_host not in expected_hosts:
            log_security_event(
                "turnstile_verify_reason",
                severity=SecurityEvent.Severity.WARNING,
                request=request,
                details={"reason": "hostname_mismatch", "returned_host": returned_host},
            )
            return False
    elif not getattr(settings, "DEBUG", False) and request is not None:
        request_host = request.get_host().split(":")[0].strip().lower()
        if not returned_host or returned_host != request_host:
            log_security_event(
                "turnstile_verify_reason",
                severity=SecurityEvent.Severity.WARNING,
                request=request,
                details={"reason": "hostname_mismatch", "returned_host": returned_host, "request_host": request_host},
            )
            return False

    returned_action = data.get("action") or ""
    if expected_action and returned_action != expected_action:
        log_security_event(
            "turnstile_verify_reason",
            severity=SecurityEvent.Severity.WARNING,
            request=request,
            details={"reason": "action_mismatch", "returned_action": returned_action, "expected_action": expected_action},
        )
        return False

    return True


def verify_cloudflare_access_jwt(token: str) -> dict | None:
    """Cryptographically verify Cloudflare Zero Trust Access JWT assertion using official JWKS."""
    team_domain = getattr(settings, "CF_ACCESS_TEAM_DOMAIN", "").strip()
    audience = getattr(settings, "CF_ACCESS_AUD", "").strip()
    if not token or not team_domain or not audience:
        return None

    issuer = f"https://{team_domain}"
    jwks_url = f"{issuer}/cdn-cgi/access/certs"

    try:
        client = _JWKS_CLIENTS.get(jwks_url)
        if client is None:
            client = PyJWKClient(jwks_url, cache_keys=True, lifespan=3600)
            _JWKS_CLIENTS[jwks_url] = client

        signing_key = client.get_signing_key_from_jwt(token)
        payload = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=audience,
            issuer=issuer,
            options={"require": ["exp", "iat", "aud", "iss"]},
        )
        return payload
    except Exception:
        return None


def log_security_event(
    event_type: str,
    severity: str = SecurityEvent.Severity.INFO,
    request=None,
    details: dict | None = None,
) -> None:
    correlation_id = getattr(request, "correlation_id", "") if request else ""
    ip_hashed = hash_ip(get_client_ip(request)) if request else ""
    path = sanitize_log_value(request.path, 255) if request else ""

    safe_details = {
        sanitize_log_value(k, 64): sanitize_log_value(v, 200)
        for k, v in (details or {}).items()
    }

    try:
        SecurityEvent.objects.create(
            event_type=sanitize_log_value(event_type, 64),
            severity=severity,
            correlation_id=correlation_id,
            ip_hash=ip_hashed,
            path=path,
            details=safe_details,
        )
    except Exception:
        pass

    security_logger.info(
        "event=%s severity=%s cid=%s path=%s details=%s",
        sanitize_log_value(event_type, 64),
        severity,
        correlation_id,
        path,
        safe_details,
    )


def log_audit_event(
    actor,
    action: str,
    target_type: str = "",
    target_id: str = "",
    before_state: dict | None = None,
    after_state: dict | None = None,
    request=None,
) -> None:
    correlation_id = getattr(request, "correlation_id", "") if request else ""
    username = getattr(actor, "username", "") if actor else ""
    AuditLog.objects.create(
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        actor_username=sanitize_log_value(username, 150),
        action=sanitize_log_value(action, 64),
        target_type=sanitize_log_value(target_type, 64),
        target_id=sanitize_log_value(target_id, 64),
        correlation_id=correlation_id,
        before_state=before_state or {},
        after_state=after_state or {},
    )
