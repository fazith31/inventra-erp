# Production Deployment Guide — InventoryPro ERP

## Target Stack
- Ubuntu Linux 22.04 / 24.04 LTS
- Python 3.12+ (with `venv`)
- MySQL Server 8.0+
- Redis 7+
- Gunicorn + Nginx (TLS via Certbot)
- Celery Worker + Celery Beat

## 1. Provision Server & Code
```bash
sudo adduser --system --group --home /srv/inventorypro inventorypro
sudo mkdir -p /srv/inventorypro /var/log/inventorypro /var/backups/inventorypro
sudo chown -R inventorypro:www-data /srv/inventorypro /var/log/inventorypro
```
Clone repository into `/srv/inventorypro`, create virtualenv, and install dependencies (`pip install -r requirements.txt` plus `gunicorn` and optionally `mysqlclient` on Linux).

## 2. Configure Production `.env`
- Set `DJANGO_ENV=production` and `DJANGO_DEBUG=False`.
- Set strong random `DJANGO_SECRET_KEY` and Fernet `TENANT_DB_ENCRYPTION_KEY`.
- Configure `CENTRAL_DB_*` and a scoped `TENANT_PROVISION_DB_*` user with `CREATE DATABASE`, `DROP DATABASE`, `CREATE USER`, and `GRANT` rights.
- Set `TENANT_CREATE_MYSQL_USER=True` so every tenant gets its own least-privilege MySQL user.
- Set `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, and `RAZORPAY_WEBHOOK_SECRET`.
- Set `SECURE_SSL_REDIRECT=True`, `SESSION_COOKIE_SECURE=True`, `CSRF_COOKIE_SECURE=True`.
- Set `CELERY_TASK_ALWAYS_EAGER=False` and point `REDIS_URL` to Redis.

## 3. Migrate & Seed
```bash
python manage.py migrate
python manage.py seed_plans
python manage.py collectstatic --noinput
python manage.py createsuperuser
python manage.py migrate_tenants
```

## 4. Enable systemd Services & Nginx
```bash
sudo cp deploy/gunicorn.service deploy/celery.service deploy/celery-beat.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now gunicorn celery celery-beat
sudo cp deploy/nginx.conf /etc/nginx/sites-available/inventorypro
sudo ln -s /etc/nginx/sites-available/inventorypro /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

## 5. Automated MySQL Backups & Recovery
Add to root crontab (`sudo crontab -e`):
```cron
0 2 * * * /srv/inventorypro/deploy/backup_mysql.sh >> /var/log/inventorypro/backup.log 2>&1
```
**Restore a single tenant database:**
```bash
gunzip -c /var/backups/inventorypro/<TIMESTAMP>/erp_tenant_0001.sql.gz \
  | mysql --defaults-extra-file=/root/.my.cnf erp_tenant_0001
```
