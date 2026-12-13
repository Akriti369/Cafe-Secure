from django.apps import AppConfig
from django.conf import settings
from django.core.checks import Warning, register


@register(deploy=True)
def check_production_security_posture(app_configs, **kwargs):
    warnings = []
    if not getattr(settings, "DEBUG", False):
        if not getattr(settings, "CF_ACCESS_ENABLED", False):
            warnings.append(
                Warning(
                    "CF_ACCESS_ENABLED is False in production.",
                    hint="Enable Cloudflare Zero Trust Access in front of /staff/ and set CF_ACCESS_TEAM_DOMAIN and CF_ACCESS_AUD.",
                    id="coffee.W001",
                )
            )
        if not getattr(settings, "STAFF_ALLOWED_HOSTS", []):
            warnings.append(
                Warning(
                    "STAFF_ALLOWED_HOSTS is empty in production.",
                    hint="Restrict /staff/ endpoints to a dedicated staff hostname where supported.",
                    id="coffee.W002",
                )
            )
        db_opts = (getattr(settings, "DATABASES", {}).get("default") or {}).get("OPTIONS") or {}
        if db_opts.get("sslmode") == "require" and not db_opts.get("sslrootcert"):
            warnings.append(
                Warning(
                    "Database TLS uses sslmode=require without certificate verification (sslrootcert).",
                    hint="Set DB_SSLMODE=verify-full and DB_SSLROOTCERT to the CA bundle path where supported.",
                    id="coffee.W003",
                )
            )
    return warnings


class SecurityConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.security"
    verbose_name = "Security & Audit"
