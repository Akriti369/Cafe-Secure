# Incident Response Procedure — कॉफी

1. **Detection**: Monitor `logs/security.log` and `/staff/dashboard/security/` for spikes in `invalid_payment_signature`, `invalid_webhook_signature`, `rbac_permission_denied`, or `staff_login_rate_limited`.
2. **Containment**: Revoke active staff sessions (`python manage.py clearsessions`), enable Cloudflare Under Attack Mode if experiencing volumetric abuse, or temporarily disable affected endpoints.
3. **Credential Rotation**: Rotate `SECRET_KEY`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`, and database/Redis passwords in `.env` and restart containers.
4. **Evidence Preservation**: Archive `logs/security.log`, Nginx access logs, and `AuditLog` exports before cleanup.
5. **Remediation & Recovery**: Patch root cause, add regression test in `tests/security/`, run CI checks, and deploy a clean container image or roll back to the previous verified image digest.
