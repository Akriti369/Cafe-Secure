# ☕ कॉफी — Brewed for the pause.

A security-first, editorial café web application combining immersive visual storytelling, interactive drink recommendations, secure guest checkout, and concurrency-safe table reservations.

Built to deliver a seamless café experience without compromising application security.

[![Live Demo](https://img.shields.io/badge/Live_Demo-Visit_Café-2D5A3D?style=for-the-badge&logo=vercel&logoColor=white)](https://cafe-secure.vercel.app)
![Django](https://img.shields.io/badge/Django-5.2_LTS-092E20?style=for-the-badge&logo=django)
![Security](https://img.shields.io/badge/Security-First-16834B?style=for-the-badge&logo=shield&logoColor=white)
![Payment](https://img.shields.io/badge/Payment-Test_Mode-02042B?style=for-the-badge&logo=razorpay)

---

## 🛠️ Tech Stack

### Backend & Database

[![Backend](https://skillicons.dev/icons?i=python,django,postgres,redis)](https://skillicons.dev)

### Frontend & Animation

[![Frontend](https://skillicons.dev/icons?i=html,css,js)](https://skillicons.dev)

![GSAP](https://img.shields.io/badge/GSAP-88CE02?style=for-the-badge&logo=greensock&logoColor=black)
![ScrollTrigger](https://img.shields.io/badge/ScrollTrigger-88CE02?style=for-the-badge)
![HTML5 Canvas](https://img.shields.io/badge/HTML5_Canvas-E34F26?style=for-the-badge&logo=html5&logoColor=white)

### Infrastructure & Deployment

[![Infrastructure](https://skillicons.dev/icons?i=nginx,vercel,github,githubactions)](https://skillicons.dev)

![Vercel](https://img.shields.io/badge/Vercel_Serverless-Python_3.12-000000?style=for-the-badge&logo=vercel&logoColor=white)
![Neon](https://img.shields.io/badge/Neon-00E599?style=for-the-badge&logo=neon&logoColor=black)
![Upstash](https://img.shields.io/badge/Upstash-00E9A3?style=for-the-badge&logo=upstash&logoColor=black)

*Gunicorn/Nginx are supported for optional self-hosted deployments; the live demo runs on Vercel Serverless (`@vercel/python`, Python 3.12).*

### Payment, Security & Testing

![Razorpay](https://img.shields.io/badge/Razorpay-02042B?style=for-the-badge&logo=razorpay&logoColor=white)
![Pytest](https://img.shields.io/badge/Pytest-0A9EDC?style=for-the-badge&logo=pytest&logoColor=white)
![Bandit](https://img.shields.io/badge/Bandit-FFD43B?style=for-the-badge&logo=python&logoColor=black)
![Pip Audit](https://img.shields.io/badge/Pip_Audit-3776AB?style=for-the-badge&logo=python&logoColor=white)

---

## 🏗️ System Architecture

[![Architecture diagram of Cafe-Secure](https://gitdiagram.com/akriti369/cafe-secure/diagram.png)](https://gitdiagram.com/akriti369/cafe-secure?utm_source=readme&utm_medium=picture)

*Click on the diagram to explore the interactive system architecture.*

---

### 🛒 Secure Guest Checkout

- No mandatory customer account creation.
- Server-computed pricing using integer paise.
- High-entropy hashed order tracking tokens.
- Razorpay test-mode checkout integration.
- Constant-time HMAC-SHA256 payment verification.
- Raw-body webhook signature verification.

### 📅 Table Reservations

- Interactive reservation slot calendar.
- Concurrency-safe table allocation.
- Atomic database transactions.
- Row-level locking using `select_for_update()`.
- Automatic reservation hold expiry.
- Token-scoped reservation cancellation.

### 🔐 Private Staff Dashboard

- Argon2id password hashing.
- TOTP-based multi-factor authentication.
- Role-based access control.
- Audit logging for staff operations.

---

## 🛡️ Security Architecture

Security is integrated into the application design rather than treated as an afterthought.

| Security Layer | Implementation |
|---|---|
| Authentication | Argon2id password hashing |
| Multi-Factor Authentication | TOTP |
| Authorization | Role-Based Access Control |
| SQL Injection Protection | Django ORM |
| XSS Protection | Template escaping and Content Security Policy |
| CSRF Protection | Django CSRF middleware |
| Payment Integrity | HMAC-SHA256 verification |
| Price Manipulation Protection | Server-side price calculation |
| Duplicate Order Protection | Idempotency keys |
| Reservation Concurrency | Atomic transactions and row-level locking |
| Rate Limiting | Redis-backed rate limiting |
| Order Privacy | High-entropy hashed tracking tokens |
| Security Monitoring | Audit logging |
| Static Security Analysis | Bandit |
| Dependency Auditing | pip-audit |
| Automated Testing | Pytest and GitHub Actions |

Security controls are subject to ongoing testing and verification. Known limitations are documented separately.

---

## 👥 Staff Access Roles

| Role | Responsibility |
|---|---|
| `SUPER_ADMIN` | Administrative access |
| `MANAGER` | Café operations management |
| `ORDER_STAFF` | Order management |
| `RESERVATION_STAFF` | Reservation management |
| `AUDITOR` | Audit and security review |

---

## 🚀 Quick Start

### 1. Clone the Repository

```bash
git clone https://github.com/Akriti369/Cafe-Secure.git
cd Cafe-Secure
```

### 2. Create a Virtual Environment

```bash
python -m venv .venv
```

Windows:

```bash
.venv\Scripts\activate
```

Linux / macOS:

```bash
source .venv/bin/activate
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables

Create a local `.env` file using `.env.example` as a reference.

Configure the required database, Redis, Django, and Razorpay credentials.

Never commit actual credentials or secrets to version control.

### 5. Apply Database Migrations

```bash
python manage.py migrate
```

### 6. Seed Cafe Data

```bash
python manage.py seed_cafe_data
```

### 7. Start the Development Server

```bash
python manage.py runserver
```

Open:

http://127.0.0.1:8000/

---

## 🧪 Testing & Security Auditing

### Django System Checks

```bash
python manage.py check
```

### Automated Tests

```bash
python -m pytest
```

### Static Security Analysis

```bash
bandit -r .
```

### Dependency Vulnerability Audit

```bash
pip-audit
```

GitHub Actions is used for automated checks and security testing.

---

## 📚 Documentation

| Document | Description |
|---|---|
| [Architecture](docs/architecture.md) | System design and application components |
| [STRIDE Threat Model](docs/threat_model.md) | Threat identification and risk assessment |
| [Security Controls](docs/security_controls.md) | Implemented security mechanisms |
| [Deployment & Recovery](docs/deployment.md) | Deployment and recovery procedures |
| [Incident Response](docs/incident_response.md) | Security incident handling |
| [Known Limitations](docs/known_limitations.md) | Current limitations and improvement areas |

---

## 🌐 Live Deployment

[![Visit Café](https://img.shields.io/badge/Explore-Our_Café-2D5A3D?style=for-the-badge&logo=vercel&logoColor=white)](https://cafe-secure.vercel.app)

**Live URL:** https://cafe-secure.vercel.app

> Razorpay integration operates in test mode. No real financial transactions are intended.

---

<div align="center">

### ☕ कॉफी

*Brewed for the pause. Engineered for security.*
Where thoughtful design meets secure engineering.

</div>