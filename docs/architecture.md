# System Architecture — कॉफी (Brewed for the pause.)

## 1. Architectural Overview

**कॉफी** is a security-first, server-rendered Django web application with a custom editorial HTML5/CSS3/Vanilla JS frontend, GSAP ScrollTrigger + Canvas scroll-driven hero animation, PostgreSQL relational persistence, Redis rate-limiting/ephemeral state, and Razorpay hosted checkout.

```text
Public Customers
  │
  ▼ HTTPS (TLS 1.3)
Cloudflare CDN / WAF / Turnstile
  │
  ▼ Outbound-only Encrypted Tunnel (cloudflared)
Nginx Reverse Proxy (static files, request size/rate/timeout limits, security headers)
  │
  ▼ Unix socket / internal HTTP
Gunicorn WSGI Server (non-root, worker/timeout limits)
  │
  ▼
Django 5.x Application (CSRF, CSP, RBAC, ORM, Argon2id, Razorpay SDK, TOTP MFA)
  ├──► PostgreSQL 16 (private network, row-level locking, CHECK/UNIQUE constraints)
  └──► Redis 7 (private network, distributed rate-limiting, ephemeral holds/cache)

Staff / Administrators
  │
  ▼ Cloudflare Zero Trust Access (Identity + Device/Email Policy)
Protected Admin Hostname (admin.coffee-cafe.example)
  │
  ▼
Nginx → Gunicorn → Django Staff Portal (Argon2id + TOTP MFA + RBAC + Audit Logs)

Payment Gateway
  Django ──► Razorpay Orders API (server-side paise calculation)
  Razorpay ──► Dedicated Webhook Endpoint (HMAC-SHA256 raw body verification)
```

## 2. Trust Boundaries

| Boundary | Untrusted Side | Trusted Side | Enforcement Controls |
| --- | --- | --- | --- |
| **TB-1: Edge / Public Internet** | Public browsers, bots, scanners | Cloudflare Edge & Tunnel | TLS, WAF, Turnstile, no public origin IP/ports |
| **TB-2: Reverse Proxy** | External HTTP requests | Nginx → Gunicorn | `client_max_body_size`, timeouts, `ALLOWED_HOSTS`, proxy header stripping |
| **TB-3: Browser ↔ Django** | Cart JSON, form inputs, query params | Django Views & Services | Server-side price lookup, schema validation, CSRF, strict CSP |
| **TB-4: Public ↔ Staff Admin** | Public hostname visitors | Staff Portal (`STAFF_ADMIN_ENABLED` / Zero Trust) | Cloudflare Access JWT/header verification (when enabled) + Django session + TOTP MFA + RBAC |
| **TB-5: Django ↔ Razorpay** | Browser callbacks, webhook payloads | Verified payment state | HMAC-SHA256 constant-time signature verification, raw-body webhook check, idempotency |
| **TB-6: App ↔ Data Layer** | Application queries | PostgreSQL & Redis | Private Docker network, least-privilege DB user, no public ports |

## 3. Data Flows

### 3.1 Guest Ordering & Payment Flow
1. Browser maintains display-only cart state (or session-backed cart) and submits item IDs, customization option IDs, and quantities to `POST /orders/checkout/`.
2. Django validates Turnstile token (when enabled), honeypot, rate limits, and input schema.
3. Inside `transaction.atomic()`, Django fetches authoritative `MenuItem` and `CustomizationOption` prices from PostgreSQL, computes total in integer **paise**, creates `Order` (`PENDING_PAYMENT` or `CONFIRMED` for pay-at-café) and `OrderItem` snapshots, and generates a 256-bit cryptographically random tracking token (storing only its SHA-256 hash).
4. For online payment, Django calls Razorpay Orders API with the server-computed paise amount and creates a `Payment` record (`CREATED`).
5. Customer completes Razorpay Checkout. Browser sends `razorpay_payment_id`, `razorpay_order_id`, `razorpay_signature` to `POST /payments/verify/`.
6. Django verifies the HMAC-SHA256 signature in constant time, locks the `Order` and `Payment` rows (`select_for_update`), verifies amount/currency/order match, and atomically transitions `Payment` → `CAPTURED` and `Order` → `CONFIRMED`.
7. Asynchronous `POST /payments/webhook/` verifies `X-Razorpay-Signature` against the raw request body and handles duplicate/out-of-order events idempotently.

### 3.2 Concurrency-Safe Table Reservation Flow
1. Customer selects date, time slot, party size, and seating preference.
2. Django validates date range (today through `MAX_ADVANCE_DAYS`), café opening hours, party size limits, rate limits, and Turnstile.
3. Inside `transaction.atomic()`, Django queries candidate `CafeTable` rows with `select_for_update()`, checks overlapping active reservations (`PENDING`, `CONFIRMED`) for the requested time window, and assigns an available table.
4. A `PENDING` reservation (with `expires_at` hold) or `CONFIRMED` reservation is created alongside a hashed 256-bit cancellation/status token.
5. Stale `PENDING` holds past `expires_at` are automatically expired so attackers cannot permanently exhaust table inventory.

## 4. Database Schema Overview

- **`menu.Category`**: Menu categories (Hot Coffee, Cold Coffee, Tea & Non-Coffee, Soft Drinks, Mocktails, Shakes, Café Food, Desserts & Bakery).
- **`menu.MenuItem`**: Name, slug, category, description, base price (paise), veg/dietary flags, ingredients, allergens (demonstration notice), availability, featured flags.
- **`menu.CustomizationGroup` & `CustomizationOption`**: Size, milk, sweetness, ice, extra shot, flavour add-ons, whipped cream with server-authoritative `price_delta_paise`.
- **`orders.Order`**: Public `order_code`, `tracking_token_hash`, `tracking_expires_at`, customer name, masked/minimal contact, order type (`PICKUP`, `DINE_IN`), payment method (`ONLINE`, `PAY_AT_CAFE`), status state machine, `subtotal_paise`, `tax_paise`, `total_paise`, idempotency key.
- **`orders.OrderItem`**: Snapshot of item name, unit price, customizations JSON, quantity, line total (paise).
- **`payments.Payment`**: Linked `Order`, `razorpay_order_id`, `razorpay_payment_id` (unique), `amount_paise`, `currency`, `status` state machine, `raw_event_id` for webhook deduplication.
- **`reservations.CafeTable`**: Table number, capacity, seating zone (`INDOOR`, `WINDOW`, `LOUNGE`, `PATIO`), active flag.
- **`reservations.Reservation`**: `reservation_code`, `token_hash`, `table` (FK), `reservation_date`, `time_slot`, `guest_count`, `status` (`PENDING`, `CONFIRMED`, `COMPLETED`, `CANCELLED`, `EXPIRED`), `expires_at`, customer name/contact, notes.
- **`accounts.StaffUser`**: Custom user with `role` (`SUPER_ADMIN`, `MANAGER`, `ORDER_STAFF`, `RESERVATION_STAFF`, `AUDITOR`), Argon2id password hashing, TOTP MFA secret/enabled flag, failed login tracking, lockout timestamp.
- **`security.SecurityEvent` & `security.AuditLog`**: Structured security events and immutable administrative audit trail with correlation IDs.

## 5. Endpoint Inventory

| Method | Path | Access | Purpose |
| --- | --- | --- | --- |
| `GET` | `/` | Public | Cinematic homepage + scroll animation + menu reveal |
| `GET` | `/menu/` | Public | Full café menu with search, category, price, dietary filters |
| `GET` | `/menu/item/<slug>/` | Public | Product detail & customization builder |
| `GET` | `/find-your-drink/` | Public | Deterministic local drink recommender |
| `POST` | `/cart/add/`, `/cart/update/`, `/cart/remove/`, `GET /cart/` | Public (CSRF) | Session-backed cart with server-verified pricing |
| `GET, POST` | `/orders/checkout/` | Public (CSRF + Rate Limit + Turnstile) | Guest checkout |
| `GET` | `/orders/track/<token>/` | Scoped Token | Guest order status & digital receipt |
| `POST` | `/payments/verify/` | Public (CSRF + Signature) | Razorpay checkout callback verification |
| `POST` | `/payments/webhook/` | Razorpay HMAC | Raw-body webhook handler (CSRF-exempt with strict HMAC) |
| `GET, POST` | `/reservations/` | Public (CSRF + Rate Limit + Turnstile) | Interactive calendar & table booking |
| `GET` | `/reservations/status/<token>/` | Scoped Token | View reservation status |
| `POST` | `/reservations/cancel/<token>/` | Scoped Token + CSRF | Authorized guest cancellation |
| `GET` | `/about/`, `/gallery/`, `/location/`, `/contact/` | Public | Brand story, gallery, 36 Mall location, contact & policies |
| `GET, POST` | `/staff/login/`, `/staff/mfa/`, `/staff/logout/` | Staff (Rate Limited) | Staff authentication + TOTP MFA |
| `GET, POST` | `/staff/...` | Staff (RBAC + MFA) | Orders, reservations, menu, analytics, audit logs |
| `GET` | `/health/` | Internal / Minimal | Minimal health check (no secrets or internals) |
