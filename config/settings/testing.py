"""Testing settings: uses PostgreSQL in CI/staging when DATABASE_URL is provided."""

import os
from urllib.parse import urlparse
from .base import *  # noqa: F401, F403

DEBUG = False
SECRET_KEY = "test-only-deterministic-key-not-for-production-use-9x8y7z"
ALLOWED_HOSTS = ["testserver", "localhost", "127.0.0.1", "staff.coffee-cafe.example", "coffee-cafe.example"]
CSRF_TRUSTED_ORIGINS = ["http://testserver", "http://localhost"]

_db_url_raw = os.environ.get("DATABASE_URL", "")
if _db_url_raw.startswith("postgres"):
    _db_url = urlparse(_db_url_raw)
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": _db_url.path.lstrip("/"),
            "USER": _db_url.username,
            "PASSWORD": _db_url.password,
            "HOST": _db_url.hostname,
            "PORT": _db_url.port or 5432,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:",
        }
    }

try:
    import _argon2_cffi_bindings  # noqa: F401
    PASSWORD_HASHERS = [
        "django.contrib.auth.hashers.Argon2PasswordHasher",
        "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    ]
except ImportError:
    PASSWORD_HASHERS = [
        "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    ]

SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SECURE_SSL_REDIRECT = False
TURNSTILE_ENABLED = False
STAFF_MFA_REQUIRED = False
SECURITY_FAIL_CLOSED = False
MFA_ENCRYPTION_KEY = "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="
RAZORPAY_KEY_ID = "rzp_test_unit_test_key"
RAZORPAY_KEY_SECRET = "unit_test_razorpay_secret_key_12345"
RAZORPAY_WEBHOOK_SECRET = "unit_test_webhook_secret_67890"
