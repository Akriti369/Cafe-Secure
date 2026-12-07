# Deployment & Backup Recovery Guide — कॉफी

## 1. Local Development Setup
```bash
python -m venv .venv
.venv\Scripts\activate  # or source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_cafe_data
python manage.py runserver
```

## 2. Production Deployment (Docker Compose + Nginx + Cloudflare Tunnel)
1. Copy `.env.example` to `.env` and populate strong, unique values for `SECRET_KEY` (50+ chars), `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, and `RAZORPAY_*` keys.
2. Build and launch services:
   ```bash
   docker compose up -d --build
   docker compose exec web python manage.py migrate
   docker compose exec web python manage.py collectstatic --noinput
   docker compose exec web python manage.py seed_cafe_data
   ```
3. Create the initial Super Administrator (never use default passwords):
   ```bash
   docker compose exec web python manage.py createsuperuser
   ```
4. Configure `cloudflared` tunnel to forward public HTTPS traffic to `http://127.0.0.1:8080` (Nginx) with zero public inbound ports on the host firewall.
5. Configure Cloudflare Zero Trust Access policy on your dedicated staff hostname (e.g., `staff.yourdomain.example`) and set `CF_ACCESS_ENABLED=True` and `STAFF_ALLOWED_HOSTS=staff.yourdomain.example`.

## 3. Database Backup & Restore Verification
```bash
# Encrypted backup
docker compose exec -T db pg_dump -U coffee_app coffee_cafe | gpg --symmetric --cipher-algo AES256 -o backup_$(date +%F).sql.gpg

# Restore test into staging
gpg -d backup_YYYY-MM-DD.sql.gpg | docker compose exec -T db psql -U coffee_app coffee_cafe
```
