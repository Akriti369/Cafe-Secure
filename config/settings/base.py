"""Base Django settings for कॉफी — Brewed for the pause."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def env_bool(name: str, default: bool = False) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def env_list(name: str, default: str = "") -> list[str]:
    raw = os.environ.get(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


SECRET_KEY = os.environ.get("SECRET_KEY", "")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.security.apps.SecurityConfig",
    "apps.core.apps.CoreConfig",
    "apps.accounts.apps.AccountsConfig",
    "apps.menu.apps.MenuConfig",
    "apps.cart.apps.CartConfig",
    "apps.orders.apps.OrdersConfig",
    "apps.payments.apps.PaymentsConfig",
    "apps.reservations.apps.ReservationsConfig",
    "apps.dashboard.apps.DashboardConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "apps.security.middleware.CorrelationIdMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.security.middleware.StaffSessionSecurityMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.security.middleware.SecurityHeadersMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.cafe_config",
                "apps.cart.context_processors.cart_summary",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# Authentication & Password Hashing (Argon2id primary)
AUTH_USER_MODEL = "accounts.StaffUser"

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_URL = "/staff/login/"
LOGIN_REDIRECT_URL = "/staff/dashboard/"
LOGOUT_REDIRECT_URL = "/"

LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Session & Cookie Security
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_IDLE_TIMEOUT_SECONDS = int(os.environ.get("SESSION_IDLE_TIMEOUT_SECONDS", "1800"))
SESSION_ABSOLUTE_TIMEOUT_SECONDS = int(os.environ.get("SESSION_ABSOLUTE_TIMEOUT_SECONDS", "28800"))

CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"
CSRF_USE_SESSIONS = False

X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

# Request size limits (2 MB max)
DATA_UPLOAD_MAX_MEMORY_SIZE = 2097152
FILE_UPLOAD_MAX_MEMORY_SIZE = 2097152

# Café Business Configuration
CAFE_CONFIG = {
    "name": os.environ.get("CAFE_NAME", "कॉफी"),
    "tagline": os.environ.get("CAFE_TAGLINE", "Brewed for the pause."),
    "location_name": os.environ.get("CAFE_LOCATION_NAME", "36 Mall"),
    "address": os.environ.get("CAFE_ADDRESS", "Unit G-12, 36 Mall (Configurable Demonstration Address)"),
    "city": os.environ.get("CAFE_CITY", "City Name (Configurable)"),
    "opening_hours": os.environ.get("CAFE_OPENING_HOURS", "09:00 AM – 11:00 PM Daily"),
    "open_hour": int(os.environ.get("CAFE_OPEN_HOUR", "9")),
    "close_hour": int(os.environ.get("CAFE_CLOSE_HOUR", "23")),
    "contact_phone": os.environ.get("CAFE_CONTACT_PHONE", "+91-00000-00000"),
    "contact_email": os.environ.get("CAFE_CONTACT_EMAIL", "hello@coffee-cafe.example"),
    "directions_url": os.environ.get("CAFE_DIRECTIONS_URL", "https://maps.google.com/?q=36+Mall"),
}

# Razorpay Configuration (Test Mode)
RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "")
RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "")
RAZORPAY_WEBHOOK_SECRET = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")

# Cloudflare Turnstile
TURNSTILE_ENABLED = env_bool("TURNSTILE_ENABLED", False)
TURNSTILE_SITE_KEY = os.environ.get("TURNSTILE_SITE_KEY", "")
TURNSTILE_SECRET_KEY = os.environ.get("TURNSTILE_SECRET_KEY", "")
TURNSTILE_EXPECTED_HOSTNAMES = env_list("TURNSTILE_EXPECTED_HOSTNAMES", "")

# Cloudflare Zero Trust Access & Trusted Proxy CIDRs
CF_ACCESS_ENABLED = env_bool("CF_ACCESS_ENABLED", False)
CF_ACCESS_TEAM_DOMAIN = os.environ.get("CF_ACCESS_TEAM_DOMAIN", "")
CF_ACCESS_AUD = os.environ.get("CF_ACCESS_AUD", "")
STAFF_ALLOWED_HOSTS = env_list("STAFF_ALLOWED_HOSTS", "")
TRUSTED_PROXY_IPS = env_list("TRUSTED_PROXY_IPS", "127.0.0.1")
TRUST_CF_CONNECTING_IP = env_bool("TRUST_CF_CONNECTING_IP", False)

# Staff MFA & Encryption
STAFF_MFA_REQUIRED = env_bool("STAFF_MFA_REQUIRED", False)
MFA_ENCRYPTION_KEY = os.environ.get("MFA_ENCRYPTION_KEY", "")
SECURITY_FAIL_CLOSED = env_bool("SECURITY_FAIL_CLOSED", False)

# Business & Abuse Limits
MAX_ORDER_ITEMS = 50
MAX_LINE_QUANTITY = 20
MAX_ORDER_AMOUNT_PAISE = 5000000  # ₹50,000 max per guest order
MAX_UNPAID_ORDERS_PER_IP = 3
ORDER_TOKEN_TTL_HOURS = 48
ORDER_UNPAID_EXPIRY_MINUTES = 30
RESERVATION_MAX_ADVANCE_DAYS = 30
RESERVATION_MAX_PARTY_SIZE = 10
RESERVATION_HOLD_MINUTES = 15
RESERVATION_DAILY_CONTACT_QUOTA = 3
CONTACT_VERIFICATION_REQUIRED = env_bool("CONTACT_VERIFICATION_REQUIRED", False)
TAX_RATE_PERCENT = 5

REDIS_URL = os.environ.get("REDIS_URL", "")

IS_VERCEL = bool(os.environ.get("VERCEL"))

if not IS_VERCEL:
    LOGS_DIR = BASE_DIR / "logs"
    LOGS_DIR.mkdir(exist_ok=True)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "structured": {
            "format": "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "structured",
        },
        **(
            {}
            if IS_VERCEL
            else {
                "security_file": {
                    "class": "logging.handlers.RotatingFileHandler",
                    "filename": str(LOGS_DIR / "security.log"),
                    "maxBytes": 5 * 1024 * 1024,
                    "backupCount": 5,
                    "formatter": "structured",
                },
            }
        ),
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": "WARNING",
        },
        "coffee.security": {
            "handlers": ["console"] if IS_VERCEL else ["console", "security_file"],
            "level": "INFO",
            "propagate": False,
        },
    },
}
