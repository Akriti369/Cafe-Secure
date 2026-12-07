# कॉफी — Brewed for the pause.

A security-first, editorial café web application built with **Django 5.1**, **PostgreSQL**, **Redis**, **Nginx**, **Gunicorn**, **GSAP ScrollTrigger + HTML5 Canvas**, and **Razorpay Test-Mode Checkout**.

## Key Features
- **Signature Scroll-Driven Coffee Animation**: 5-scene GSAP ScrollTrigger + Canvas animation (Pause → Tilt → Spill → Liquid Wave Transition → Menu Reveal) with `prefers-reduced-motion` and `<noscript>` support.
- **Complete Café Menu**: Hot Coffee, Cold Coffee, Tea & Non-Coffee, Soft Drinks (including Diet Coke), Mocktails & Refreshers, Shakes & Smoothies, Café Food, and Desserts & Bakery, with search, category, price, and dietary filters.
- **Interactive Features**: Deterministic local *Find Your Drink* recommender, *Build Your Drink* customization builder, and slide-out Shopping Bag drawer.
- **Guest Checkout & Razorpay Verification**: No customer accounts; server-computed integer paise totals, high-entropy hashed tracking tokens, constant-time HMAC-SHA256 payment & raw-body webhook verification.
- **Concurrency-Safe Table Reservations**: Interactive slot calendar, `transaction.atomic()` + `select_for_update()` table allocation, automatic hold expiry, and token-scoped cancellation.
- **Private Staff Dashboard**: Argon2id password hashing, TOTP MFA, role-based access control (`SUPER_ADMIN`, `MANAGER`, `ORDER_STAFF`, `RESERVATION_STAFF`, `AUDITOR`), and immutable audit logging.

## Quick Start (Local)
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_cafe_data
python manage.py runserver
```

## Documentation
- [Architecture](docs/architecture.md)
- [STRIDE Threat Model](docs/threat_model.md)
- [Security Controls](docs/security_controls.md)
- [Deployment & Recovery](docs/deployment.md)
- [Incident Response](docs/incident_response.md)
- [Known Limitations](docs/known_limitations.md)
