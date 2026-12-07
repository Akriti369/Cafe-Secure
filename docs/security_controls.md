# Security Controls & Verification Matrix — कॉफी

| Control | Implementation | Verification Status |
| --- | --- | --- |
| **Server-Side Pricing** | `apps/cart/services.py` & `apps/orders/views.py` compute totals in integer paise from PostgreSQL/ORM | Implemented & Tested (`pytest`) |
| **Razorpay Signature & Webhook Verification** | `apps/payments/services.py` uses `hmac.compare_digest` on `order_id|payment_id` and raw webhook body | Implemented & Tested (`pytest`) |
| **Concurrency-Safe Reservations** | `apps/reservations/services.py` uses `transaction.atomic()` + `select_for_update()` + hold expiry | Implemented & Tested (`pytest`) |
| **Scoped High-Entropy Guest Tokens** | `secrets.token_urlsafe(32)` + SHA-256 hash stored in DB; TTL expiry | Implemented & Tested (`pytest`) |
| **RBAC & Staff MFA** | `StaffUser.Role` + `@require_role(...)` + `pyotp` TOTP MFA + Argon2id hashing | Implemented & Tested (`pytest`) |
| **Strict Security Headers & CSP** | `SecurityHeadersMiddleware` (`default-src 'self'`, `frame-ancestors 'none'`, `no-store` on private routes) | Implemented & Tested (`pytest`) |
| **Rate Limiting & Turnstile** | `check_rate_limit` (Redis/cache) + `verify_turnstile` fail-closed when enabled | Implemented (Turnstile live check requires Cloudflare keys) |
| **Cloudflare Tunnel & Zero Trust Access** | `StaffSessionSecurityMiddleware` checks `STAFF_ALLOWED_HOSTS` & `CF-Access-Jwt-Assertion` when enabled | Configured for Production (External service setup required) |
