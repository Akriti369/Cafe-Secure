"""Custom StaffUser model with RBAC, encrypted TOTP MFA, OTP replay protection, and session revocation."""

from datetime import timedelta
import hashlib
import hmac
import secrets

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone


def _get_fernet() -> Fernet:
    key = getattr(settings, "MFA_ENCRYPTION_KEY", "")
    if not key:
        raise ValueError("MFA_ENCRYPTION_KEY is not configured.")
    return Fernet(key.encode("utf-8"))


class StaffUser(AbstractUser):
    """Staff-only user model. Public customer registration is prohibited."""

    class Role(models.TextChoices):
        SUPER_ADMIN = "SUPER_ADMIN", "Super Administrator"
        MANAGER = "MANAGER", "Manager"
        ORDER_STAFF = "ORDER_STAFF", "Order Management Staff"
        RESERVATION_STAFF = "RESERVATION_STAFF", "Reservation Staff"
        AUDITOR = "AUDITOR", "Read-only Auditor"

    role = models.CharField(
        max_length=32,
        choices=Role.choices,
        default=Role.AUDITOR,
        db_index=True,
    )
    mfa_enabled = models.BooleanField(default=False)
    mfa_secret_encrypted = models.TextField(blank=True)
    last_totp_step = models.BigIntegerField(default=0)
    recovery_code_hashes = models.JSONField(default=list, blank=True)

    # Incrementing session_version revokes all active sessions on role/MFA/password/disable changes
    session_version = models.PositiveIntegerField(default=1)

    failed_login_attempts = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    last_password_change = models.DateTimeField(default=timezone.now)

    def set_mfa_secret(self, raw_secret: str) -> None:
        token = _get_fernet().encrypt(raw_secret.encode("utf-8")).decode("utf-8")
        self.mfa_secret_encrypted = token

    def get_mfa_secret(self) -> str:
        if not self.mfa_secret_encrypted:
            return ""
        try:
            return _get_fernet().decrypt(self.mfa_secret_encrypted.encode("utf-8")).decode("utf-8")
        except InvalidToken:
            return ""

    def generate_recovery_codes(self, count: int = 6) -> list[str]:
        raw_codes = [secrets.token_hex(4).upper() for _ in range(count)]
        self.recovery_code_hashes = [hashlib.sha256(c.encode("utf-8")).hexdigest() for c in raw_codes]
        self.save(update_fields=["recovery_code_hashes"])
        return raw_codes

    def consume_recovery_code(self, code: str) -> bool:
        digest = hashlib.sha256(code.strip().upper().encode("utf-8")).hexdigest()
        matched_hash = None
        for stored_hash in self.recovery_code_hashes:
            if isinstance(stored_hash, str) and hmac.compare_digest(stored_hash, digest):
                matched_hash = stored_hash
        if matched_hash is not None:
            self.recovery_code_hashes = [h for h in self.recovery_code_hashes if h != matched_hash]
            self.save(update_fields=["recovery_code_hashes"])
            return True
        return False

    def revoke_sessions(self) -> None:
        self.session_version += 1
        self.save(update_fields=["session_version"])

    def is_locked(self) -> bool:
        return bool(self.locked_until and self.locked_until > timezone.now())

    def record_failed_login(self, max_attempts: int = 5, lock_minutes: int = 15) -> None:
        self.failed_login_attempts += 1
        if self.failed_login_attempts >= max_attempts:
            self.locked_until = timezone.now() + timedelta(minutes=lock_minutes)
        self.save(update_fields=["failed_login_attempts", "locked_until"])

    def reset_failed_logins(self) -> None:
        if self.failed_login_attempts or self.locked_until:
            self.failed_login_attempts = 0
            self.locked_until = None
            self.save(update_fields=["failed_login_attempts", "locked_until"])

    def has_role(self, *roles: str) -> bool:
        if not self.is_active:
            return False
        if self.role == self.Role.SUPER_ADMIN:
            return True
        return self.role in roles
