# Known Limitations & Residual Risks — कॉफी

1. **Local Execution Environment**: Docker Desktop is not installed in this development workspace; therefore `Dockerfile`, `docker-compose.yml`, and `nginx.conf` have been authored to production hardening standards but not runtime-executed in containers locally.
2. **External Service Dependencies**: Razorpay live/test API calls, Cloudflare Turnstile siteverify, and Cloudflare Zero Trust Access JWT enforcement require valid external account credentials and domain configuration during staging/production deployment.
3. **Visual Media Assets**: Local editorial SVG illustrations are provided in `static/images/` alongside the Canvas-rendered scroll animation so every route works offline under strict CSP. Replace with compressed studio WebP/AVIF photography before public launch if desired.
4. **SQLite in Dev/Test**: Local development and `pytest` use SQLite for zero-friction setup; production uses PostgreSQL 16 with row-level `select_for_update()` locking. Concurrency stress testing should be repeated against PostgreSQL in staging.
5. **No Absolute DDoS Immunity**: Application-level rate limiting mitigates single-source abuse, but distributed L7 floods depend on upstream Cloudflare WAF/rate-limiting rules.
