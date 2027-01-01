# Inventra — Multi-Tenant SaaS Architecture

## Two-Tier Database Isolation
Every registered company receives its own isolated MySQL database (`erp_tenant_0001`, `erp_tenant_0002`, …).

| Layer | Database Alias | Django Apps | Purpose |
| --- | --- | --- | --- |
| Central Control Plane | `default` (`inventorypro_central`) | `accounts`, `tenants`, `saas_platform`, `billing` | Global users, companies, encrypted tenant DB registry, memberships, plans, subscriptions, payments, webhooks, support tickets, announcements, audit logs |
| Tenant Data Plane | `tenant_XXXX` (`erp_tenant_XXXX`) | `employees`, `warehouses`, `inventory`, `suppliers`, `purchases`, `customers`, `sales`, `manufacturing`, `reports`, `notifications` | All company business data, RBAC, append-only stock ledger, PO/GRN, SO/Shipment/Return/Invoice, BOM/Production, notifications, audit history |

## Request & Task Routing Flow
1. **Authentication:** `TenantJWTAuthentication` (API) or `TenantResolutionMiddleware` (web) validates the signed token/session.
2. **Membership Re-verification:** On every request, central DB confirms active `User`, active `Company`, active `CompanyMembership`, and active `TenantDatabase`.
3. **Anti-Spoofing:** Any conflicting `X-Company-ID` header or `company_id` query parameter is blocked with `403 Forbidden` and audited in `LoginActivity` and `PlatformAuditLog`.
4. **Fail-Closed Router:** `TenantDatabaseRouter` reads the active tenant alias from `contextvars`. Accessing a tenant model without a bound tenant raises `TenantContextMissingError` — never silently falling back to `default`.
5. **Cleanup:** `finally: clear_current_tenant()` runs on every HTTP request and Celery task exit.
6. **Zero Cross-DB FKs:** Tenant models store `central_user_id` (`UUIDField`) only.

## Core Domain Guarantees
- **Append-Only Stock Ledger:** `StockMovement` rejects updates and deletions.
- **Row-Locked Stock Mutations:** `apps/inventory/services.py` uses `tenant_atomic()` + `select_for_update()` with canonical lock ordering to avoid deadlocks and concurrent race conditions across dynamic tenant DB aliases.
- **Purchase Rule:** Creating or approving a PO never changes stock; inventory increases strictly on `GoodsReceipt` posting (`accepted_quantity`).
- **Sales Rule:** Confirming an SO reserves stock; shipping deducts on-hand and releases reservation; cancelling releases remaining reservations; restockable returns restore stock.
- **Billing Security:** HMAC-SHA256 verification on both Razorpay checkout callbacks and webhooks; `WebhookEvent.event_id` enforces idempotency. No card/UPI secrets are ever stored.
