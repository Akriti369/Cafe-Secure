# STRIDE Threat Model — कॉफी (Brewed for the pause.)

## 1. Scope & Assumptions
- **Adversary Model**: External attackers and a dedicated cybersecurity evaluation team with access to both the deployed URL and complete source code.
- **No Security Through Obscurity**: All security relies on cryptographic verification, server-side authorization, database constraints, and fail-closed defaults.
- **Exclusions**: No customer accounts/passwords, no public file uploads, no card number storage.

## 2. STRIDE Matrix by Subsystem

### 2.1 Guest Checkout & Cart (`/cart/`, `/orders/checkout/`)
| Threat | Category | Attack Vector | Mitigation Control | Residual Risk |
| --- | --- | --- | --- | --- |
| Price Manipulation | Tampering | Modifying cart prices or customization fees in browser DevTools/requests | Server ignores client prices; recalculates total from PostgreSQL `MenuItem` & `CustomizationOption` in integer paise | Low |
| Negative/Excessive Quantities | Tampering / DoS | Sending `quantity: -5` or `999999` | Strict integer bounds (`1 <= qty <= 20` per line, max 50 items per order) enforced in forms & services | Low |
| Unlimited Unpaid Orders | DoS | Automated script flooding `POST /orders/checkout/` | Turnstile verification, honeypot, multi-signal rate limiting (IP + session), idempotency key | Medium (distributed botnets) |
| Order Enumeration / IDOR | Info Disclosure | Guessing sequential `/orders/track/123` | 256-bit `secrets.token_urlsafe(32)` token; SHA-256 hash stored in DB; time-limited expiry | Negligible |
| Duplicate Order Submission | Tampering | Double-clicking or replaying checkout POST | Client & server idempotency key unique constraint per active checkout | Low |

### 2.2 Razorpay Payment Integration (`/payments/verify/`, `/payments/webhook/`)
| Threat | Category | Attack Vector | Mitigation Control | Residual Risk |
| --- | --- | --- | --- | --- |
| Fake Payment Confirmation | Spoofing / Tampering | Sending forged `razorpay_payment_id` or `status=paid` from browser | Server computes expected HMAC-SHA256(`order_id|payment_id`, `RAZORPAY_KEY_SECRET`) using `hmac.compare_digest` | Negligible |
| Cross-Order Payment Reuse | Tampering | Reusing a valid signature from Order A on Order B | Unique constraint on `razorpay_payment_id`; verify `payment.razorpay_order_id == order.razorpay_order_id` and `amount_paise` match | Low |
| Webhook Forgery / Replay | Spoofing / Repudiation | Sending fake `payment.captured` webhook or replaying old webhook | Verify `X-Razorpay-Signature` against raw request body; deduplicate on `event_id` + atomic state machine | Low |
| Race Condition on Capture | Tampering | Concurrent verify callback + webhook updating same order | `transaction.atomic()` + `select_for_update()` on `Order` and `Payment`; strict allowed state transitions | Low |

### 2.3 Table Reservation System (`/reservations/`)
| Threat | Category | Attack Vector | Mitigation Control | Residual Risk |
| --- | --- | --- | --- | --- |
| Double Booking Race Condition | Tampering | Two concurrent requests booking the last table for 19:00 | `transaction.atomic()` + `select_for_update()` on `CafeTable` rows + PostgreSQL exclusion/unique-slot checks | Low |
| Inventory Exhaustion (Table Blocking) | DoS | Bot reserving all tables across all slots | Turnstile + rate limiting + per-contact daily quota + automatic expiry of unconfirmed `PENDING` holds | Medium |
| Unauthorized Cancellation | Elevation / Tampering | Cancelling another guest's reservation by ID | 256-bit scoped cancellation token (hashed in DB) required via POST + CSRF | Negligible |
| Reservation Enumeration | Info Disclosure | Probing `/reservations/status/<id>` | High-entropy token; generic 404 for invalid/expired tokens | Negligible |

### 2.4 Private Staff Dashboard (`/staff/`)
| Threat | Category | Attack Vector | Mitigation Control | Residual Risk |
| --- | --- | --- | --- | --- |
| Credential Stuffing / Brute Force | Spoofing | Automated login attempts on `/staff/login/` | Argon2id hashing, progressive rate limiting / lockout, TOTP MFA, generic error messages | Low |
| Privilege Escalation (RBAC Bypass) | Elevation of Privilege | `RESERVATION_STAFF` accessing `/staff/menu/edit/` or `/staff/audit/` | Explicit `@require_role(...)` decorator on every view; deny-by-default; server-side role checks | Low |
| Session Fixation / Hijacking | Spoofing / Info Disclosure | Stealing or fixing session cookie | `cycle_key()` on login, `HttpOnly`, `Secure`, `SameSite=Lax`, idle & absolute session timeouts | Low |
| Cloudflare Access Bypass | Elevation of Privilege | Accessing origin directly or via public hostname | Staff routes require Django auth + MFA regardless of Access; optional strict `STAFF_HOST_ONLY` & Access JWT check | Medium if origin IP leaks |

### 2.5 Frontend, Animation & Supply Chain
| Threat | Category | Attack Vector | Mitigation Control | Residual Risk |
| --- | --- | --- | --- | --- |
| Stored / Reflected / DOM XSS | Tampering / Info Disclosure | Injecting `<script>` in customer name, notes, or menu fields | Django autoescaping, `textContent` instead of `innerHTML`, strict CSP (`default-src 'self'`, no `unsafe-inline` scripts) | Low |
| Compromised CDN Scripts | Supply Chain | Malicious script loaded from third-party CDN | GSAP, fonts, and animation assets hosted locally in `static/vendor/` and `static/fonts/`; pinned versions | Low |
| Secret Leakage | Info Disclosure | `.env` or Razorpay secret committed to Git or exposed in error pages | `.gitignore`, `.env.example` placeholders, `DEBUG=False` in prod, Gitleaks in CI | Low |
