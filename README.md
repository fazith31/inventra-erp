# Inventra — Multi-Tenant SaaS ERP & Business Analytics Platform

Commercial-grade **Multi-Tenant SaaS Inventory Management & Business Analytics Platform** built with **Django 5.2, Django REST Framework, MySQL (separate database per company), Simple JWT, Pandas, NumPy, Chart.js, Celery, Redis, Razorpay, ReportLab, OpenPyXL, and OpenAPI/Swagger**.

## Overview
**Inventra** is designed for wholesalers, distributors, and manufacturing companies needing strict tenant isolation, auditable stock accounting, and analytics dashboards. Run it locally using the Quick Start below, or browse the screenshots at the bottom of this page.

## Architecture Highlights
- **Database-Per-Tenant Isolation:** Every registered company automatically receives its own dedicated MySQL database (`erp_tenant_0001`, `erp_tenant_0002`, …). Zero cross-database foreign keys (`central_user_id` UUID references validated against the central platform DB).
- **Fail-Closed Tenant Routing:** `contextvars`-scoped `TenantDatabaseRouter` raises `TenantContextMissingError` if accessed outside a verified tenant context. Anti-spoofing middleware blocks conflicting `X-Company-ID` headers / `company_id` query params with `403 Forbidden`.
- **Atomic Concurrency-Safe Inventory:** `tenant_atomic()` + row-level `select_for_update()` locking prevents negative stock and concurrent double-selling across dynamic tenant database aliases.
- **Encrypted Tenant Credentials:** Tenant DB credentials are encrypted at rest with Fernet (`cryptography`) and never exposed in templates, serializers, or logs.

## Modules Implemented (14 Django Apps)
- **SaaS Control Plane (`accounts`, `tenants`, `saas_platform`, `billing`):** Custom UUID `User` model, company registration & automated MySQL provisioning, JWT auth & multi-company workspace switcher, `Starter` / `Business` / `Enterprise` plans, quota/feature enforcement, Razorpay checkout + HMAC-SHA256 webhook verification + idempotent `WebhookEvent` processing, support tickets, announcements, audited `SupportAccessGrant`, and Super Admin portal (`/platform/`).
- **Catalog, Warehouses & Inventory (`employees`, `warehouses`, `inventory`):** RBAC (`9` system roles, `28` permissions), employee invitations, company settings, categories/units/products (barcode, archive, bulk CSV/XLSX import & export with image/size validation), multi-warehouse transfers with in-transit tracking, strictly **append-only** `StockMovement` ledger, weighted average cost valuation, reconciliations, and low-stock alerts.
- **Procurement, Sales & Invoicing (`suppliers`, `purchases`, `customers`, `sales`):** Suppliers & performance reports, Purchase Orders (`draft → pending_approval → approved → partially_received → received`), separate Goods Receipts (accepted/damaged/rejected), Customers, Sales Orders (reserve on confirm, deduct on dispatch, release on cancel), partial Shipments, restockable Sales Returns, sequential Invoices, Payments, and XML-safe ReportLab PDF generation.
- **Manufacturing, Analytics & Reports (`manufacturing`, `analytics`, `reports`, `notifications`):** Versioned Bills of Materials (BOM), 10-step Production Orders (material calc, availability check, atomic issue, partial output, wastage, unit cost), deterministic **Pandas & NumPy** analytics with interactive **Chart.js** dashboards (daily/monthly trends, 7-day moving average, category/warehouse mix), 10 report types exported in **CSV, Excel, and PDF**, in-app notifications, and tenant-safe Celery/Redis tasks.

## Documentation
- Architecture & security invariants: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- Production deployment & backups: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)

## Quick Start (Local Development — Windows PowerShell)
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env with your MySQL credentials + generated DJANGO_SECRET_KEY & TENANT_DB_ENCRYPTION_KEY
```
Create the central MySQL database:
```sql
CREATE DATABASE inventorypro_central CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```
Migrate, seed subscription plans, create a Super Admin, run tests, and start the dev server:
```powershell
python manage.py migrate
python manage.py seed_plans
python manage.py createsuperuser
python manage.py test tests.test_tenant_isolation tests.test_inventory_warehouses tests.test_purchases_sales tests.test_manufacturing_analytics tests.test_billing_webhooks -v 2
python manage.py runserver
```

Optional — populate an idempotent demo workspace (`Demo Industrial Supplies Pvt Ltd`) with sample products, warehouses, suppliers, customers, POs, SOs, invoices, BOMs, and analytics data:
```powershell
python manage.py seed_demo
```

## Key URLs
| Area | URL |
| --- | --- |
| Login / Register | `/login/`, `/register/` |
| Company ERP Dashboard | `/dashboard/` |
| Products / Warehouses / Inventory / Transfers | `/products/`, `/warehouses/`, `/inventory/`, `/transfers/` |
| Suppliers / Purchases / Customers / Sales / Invoices | `/suppliers/`, `/purchases/`, `/customers/`, `/sales/`, `/invoices/` |
| Manufacturing / Analytics / Reports | `/manufacturing/`, `/analytics/`, `/reports/` |
| Employees / Billing / Notifications / Settings | `/employees/`, `/billing/`, `/notifications/`, `/settings/` |
| SaaS Super Admin Control Plane | `/platform/` |
| OpenAPI / Swagger Docs | `/api/docs/` |

## Utility Management Commands
```powershell
python manage.py seed_plans           # Seed Starter, Business, Enterprise plans
python manage.py seed_demo            # Seed isolated demo company & sample ERP data
python manage.py migrate_tenants      # Run migrations across all tenant MySQL DBs
python manage.py check_tenant_health  # Connectivity health check on all tenant DBs
```

## Public Demo & Production Safety Checklist
Before sharing a live URL publicly or onboarding real clients:
1. Run on a Linux VPS with **MySQL 8**, **Redis**, **Celery**, **Gunicorn**, **Nginx**, and **HTTPS** (see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) and `deploy/`).
2. Set `DJANGO_ENV=production`, `DJANGO_DEBUG=False`, fresh `DJANGO_SECRET_KEY`, fresh `TENANT_DB_ENCRYPTION_KEY`, and proper `ALLOWED_HOSTS`.
3. Use a restricted MySQL user (not `root`) and keep `TENANT_CREATE_MYSQL_USER=True` in production.
4. Connect real SMTP credentials, Redis (`CELERY_TASK_ALWAYS_EAGER=False`), and Razorpay keys/webhook secrets before charging customers.
5. Separate public demo databases from client production databases, set `PUBLIC_REGISTRATION_ENABLED=False` on public demos (to protect disk space from unlimited `erp_tenant_XXXX` DB creation), and schedule periodic backups via `deploy/backup_mysql.sh`.
6. Never commit `.env`, database dumps (`*.sql`), keys, or real client data.

## Screenshots

### Dashboard
![Inventra Dashboard](docs/screenshots/01-dashboard.png)

### Products & Categories
![Inventra Products and Categories](docs/screenshots/06-products-catalog.png)

### Inventory & Append-Only Stock Ledger
![Inventra Inventory Ledger](docs/screenshots/05-inventory-ledger.png)

### Sales Orders & Shipments
![Inventra Sales Orders](docs/screenshots/02-sales-orders.png)

### Invoices
![Inventra Invoices](docs/screenshots/03-invoices.png)

### Reports & Exports (CSV / Excel / PDF)
![Inventra Reports and Exports](docs/screenshots/04-reports.png)
