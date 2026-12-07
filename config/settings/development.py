"""Development settings: uses PostgreSQL by default when DATABASE_URL is configured."""

import os
from urllib.parse import urlparse
from .base import *  # noqa: F401, F403

DEBUG = env_bool("DEBUG", True)  # noqa: F405
SECRET_KEY = os.environ.get(
    "SECRET_KEY",
    "dev-only-insecure-key-do-not-use-in-production-7f9a2c4e",
)

ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")  # noqa: F405
CSRF_TRUSTED_ORIGINS = env_list(  # noqa: F405
    "CSRF_TRUSTED_ORIGINS",
    "http://localhost:8000,http://127.0.0.1:8000",
)

_db_url_raw = os.environ.get("DATABASE_URL", "")
if _db_url_raw.startswith("postgres") and not env_bool("FORCE_SQLITE_EXPORT", False):  # noqa: F405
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
    # Local fallback only when PostgreSQL is not provisioned locally or during SQLite export
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",  # noqa: F405
        }
    }

SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SECURE_SSL_REDIRECT = False
MFA_ENCRYPTION_KEY = os.environ.get("MFA_ENCRYPTION_KEY", "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=")

# On Windows Python 3.15 alpha, _argon2_cffi_bindings DLL may not load; fall back to PBKDF2 in local dev only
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
