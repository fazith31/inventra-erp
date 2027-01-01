# InventoryPro ERP — Multi-Tenant SaaS ERP Platform

Commercial-grade **Multi-Tenant SaaS Inventory Management & Business Analytics Platform** built with **Django 5.2, Django REST Framework, MySQL (separate database per company), Simple JWT, Pandas, NumPy, Chart.js, Celery, Redis, Razorpay, ReportLab, openpyxl, and OpenAPI/Swagger**.

## Modules Implemented (All 5 Phases)
- **Phase 1 — SaaS Foundation:** Custom UUID User model, company registration, automatic MySQL DB provisioning (`erp_tenant_0001`, …), Fernet-encrypted DB credentials, fail-closed `TenantDatabaseRouter`, `contextvars` tenant binding, anti-spoofing middleware & JWT auth, RBAC (`9` system roles, `28` permissions), employee invitations, tenant isolation tests.
- **Phase 2 — Catalog, Warehouses & Inventory:** Company settings, categories, units, products (barcode, archive, bulk CSV/XLSX import & export), multiple warehouses, inter-warehouse transfers with in-transit tracking, strictly **append-only** `StockMovement` ledger, row-locked atomic inventory engine (`select_for_update()`), weighted average cost valuation, reconciliations, and low-stock alerts.
- **Phase 3 — Procurement, Sales & Invoicing:** Suppliers & performance reports, Purchase Orders (`draft → pending_approval → approved → partially_received → received`), separate Goods Receipts (accepted/damaged/rejected), Customers, Sales Orders (reserve on confirm, deduct on dispatch, release on cancel), partial Shipments, restockable Sales Returns, sequential Invoices, Payments, and XML-safe ReportLab PDF generation.
- **Phase 4 — Manufacturing, Analytics & Reports:** Versioned Bills of Materials (BOM), 10-step Production Orders (material calc, availability check, atomic issue, partial output, wastage, unit cost calculation), deterministic **Pandas & NumPy** analytics with interactive **Chart.js** dashboard, and 10 report types exported in CSV, Excel, and PDF.
- **Phase 5 — Billing, Notifications, Super Admin & Deploy:** `Starter` / `Business` / `Enterprise` plans, plan quota/feature enforcement, Razorpay checkout + HMAC-SHA256 verification + idempotent `WebhookEvent` handling, tenant-safe Celery/Redis background tasks, in-app notifications, enhanced Super Admin portal (MRR, companies, tickets, announcements, audited `SupportAccessGrant`), and production deployment configs (`deploy/` + `docs/`).

## Documentation
- Architecture & security invariants: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- Production deployment & backups: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)

## Quick Start (Windows PowerShell)
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env with your MySQL password + generated DJANGO_SECRET_KEY & TENANT_DB_ENCRYPTION_KEY
```
Create the central MySQL database:
```sql
CREATE DATABASE inventorypro_central CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```
Migrate, seed plans, create Super Admin, verify tests, and launch:
```powershell
python manage.py migrate
python manage.py seed_plans
python manage.py createsuperuser
python manage.py test tests.test_tenant_isolation tests.test_inventory_warehouses tests.test_purchases_sales tests.test_manufacturing_analytics tests.test_billing_webhooks -v 2
python manage.py runserver
```

### Key URLs
| Area | URL |
| --- | --- |
| Login / Register | `/login/`, `/register/` |
| Company ERP Dashboard | `/dashboard/` |
| Products / Warehouses / Inventory / Transfers | `/products/`, `/warehouses/`, `/inventory/`, `/transfers/` |
| Suppliers / Purchases / Customers / Sales / Invoices | `/suppliers/`, `/purchases/`, `/customers/`, `/sales/`, `/invoices/` |
| Manufacturing / Analytics / Reports | `/manufacturing/`, `/analytics/`, `/reports/` |
| Billing / Notifications / Settings | `/billing/`, `/notifications/`, `/settings/` |
| SaaS Super Admin Control Plane | `/platform/` |
| OpenAPI / Swagger Docs | `/api/docs/` |

### Utility Management Commands
```powershell
python manage.py seed_plans           # Seed Starter, Business, Enterprise plans
python manage.py migrate_tenants      # Run migrations across all tenant MySQL DBs
python manage.py check_tenant_health  # Connectivity health check on all tenant DBs
```
