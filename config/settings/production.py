"""Production settings with strict fail-closed startup validation. Never falls back to SQLite or dev."""

import os
from urllib.parse import urlparse
from .base import *  # noqa: F401, F403

DEBUG = False

SECRET_KEY = os.environ["SECRET_KEY"]
if len(SECRET_KEY) < 50 or "replace-with" in SECRET_KEY or "dev-only" in SECRET_KEY:
    raise ValueError("Production SECRET_KEY must be a strong, unique 50+ char secret.")

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS")  # noqa: F405
if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:
    raise ValueError("ALLOWED_HOSTS must be explicitly configured without wildcards in production.")

CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")  # noqa: F405
if not CSRF_TRUSTED_ORIGINS:
    raise ValueError("CSRF_TRUSTED_ORIGINS must be explicitly configured in production.")

# Enforce PostgreSQL (no SQLite fallback)
_db_url_raw = os.environ.get("DATABASE_URL", "")
if not _db_url_raw.startswith(("postgres://", "postgresql://")):
    raise ValueError("Production DATABASE_URL must be a PostgreSQL connection string.")

_db_url = urlparse(_db_url_raw)
_sslrootcert = os.environ.get("DB_SSLROOTCERT", "").strip()
_default_sslmode = "verify-full" if _sslrootcert else "require"
_db_sslmode = os.environ.get("DB_SSLMODE", _default_sslmode).strip().lower()
if _db_sslmode in ("disable", "allow", "prefer"):
    raise ValueError("Production DB_SSLMODE must enforce TLS (require, verify-ca, or verify-full).")
_db_options = {
    "connect_timeout": 5,
    "sslmode": _db_sslmode,
}
if _sslrootcert:
    _db_options["sslrootcert"] = _sslrootcert
if "-pooler." not in _db_url_raw:
    _db_options["options"] = "-c statement_timeout=10000 -c idle_in_transaction_session_timeout=15000"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": _db_url.path.lstrip("/"),
        "USER": _db_url.username,
        "PASSWORD": _db_url.password,
        "HOST": _db_url.hostname,
        "PORT": _db_url.port or 5432,
        "CONN_MAX_AGE": 0 if os.environ.get("VERCEL") else 60,
        "OPTIONS": _db_options,
    }
}

# Mandatory Redis & Fail-Closed Security in Production
REDIS_URL = os.environ.get("REDIS_URL", "")
if not REDIS_URL.startswith(("redis://", "rediss://")):
    raise ValueError("Production REDIS_URL is mandatory for distributed rate limiting.")

SECURITY_FAIL_CLOSED = True
STAFF_MFA_REQUIRED = True

MFA_ENCRYPTION_KEY = os.environ.get("MFA_ENCRYPTION_KEY", "")
if not MFA_ENCRYPTION_KEY or "replace-with" in MFA_ENCRYPTION_KEY:
    raise ValueError("MFA_ENCRYPTION_KEY is mandatory in production.")

TURNSTILE_ENABLED = env_bool("TURNSTILE_ENABLED", True)  # noqa: F405
if not TURNSTILE_ENABLED or not os.environ.get("TURNSTILE_SECRET_KEY"):
    raise ValueError("Cloudflare Turnstile must be enabled and configured in production.")

if CF_ACCESS_ENABLED and (not CF_ACCESS_TEAM_DOMAIN or not CF_ACCESS_AUD):  # noqa: F405
    raise ValueError("CF_ACCESS_TEAM_DOMAIN and CF_ACCESS_AUD are mandatory when CF_ACCESS_ENABLED=True.")

if "*" in STAFF_ALLOWED_HOSTS:  # noqa: F405
    raise ValueError("STAFF_ALLOWED_HOSTS must not contain wildcards in production.")

if os.environ.get("VERCEL") and not (STATIC_ROOT / "staticfiles.json").exists():  # noqa: F405
    WHITENOISE_USE_FINDERS = True
    _staticfiles_backend = "django.contrib.staticfiles.storage.StaticFilesStorage"
else:
    _staticfiles_backend = "whitenoise.storage.CompressedManifestStaticFilesStorage"

STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": _staticfiles_backend,
    },
}

# Trusted proxy SSL header
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = False
SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)  # noqa: F405

SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "31536000"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", False)  # noqa: F405
SECURE_HSTS_PRELOAD = env_bool("SECURE_HSTS_PRELOAD", False)  # noqa: F405
