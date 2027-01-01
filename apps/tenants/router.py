"""Strict database router separating Central Platform DB from Tenant DBs.

Rules:
1. Central apps (`accounts`, `tenants`, `saas_platform`, Django auth/admin/sessions)
   always route to `default`.
2. Tenant apps (`employees`, and future ERP modules) always route to the active
   verified tenant database alias from contextvars. If no tenant context is bound,
   a `TenantContextMissingError` is raised (fail-closed — never falls back to `default`).
3. Cross-database relations are strictly prohibited.
4. Migrations are strictly segregated: tenant tables are never created in `default`,
   and central tables are never created in tenant databases.
"""
from django.conf import settings

from .context import get_current_tenant_db_alias

CENTRAL_APP_LABELS = getattr(
    settings,
    "CENTRAL_APP_LABELS",
    {
        "admin",
        "auth",
        "contenttypes",
        "sessions",
        "messages",
        "staticfiles",
        "token_blacklist",
        "accounts",
        "saas_platform",
        "tenants",
        "billing",
    },
)

TENANT_APP_LABELS = getattr(
    settings,
    "TENANT_APP_LABELS",
    {
        "employees",
        "warehouses",
        "inventory",
        "suppliers",
        "purchases",
        "customers",
        "sales",
        "manufacturing",
        "reports",
        "notifications",
    },
)


class TenantDatabaseRouter:
    """Routes ORM reads, writes, relations, and migrations by database boundary."""

    def db_for_read(self, model, **hints):
        app_label = model._meta.app_label
        if app_label in TENANT_APP_LABELS:
            return get_current_tenant_db_alias()
        if app_label in CENTRAL_APP_LABELS:
            return "default"
        return "default"

    def db_for_write(self, model, **hints):
        app_label = model._meta.app_label
        if app_label in TENANT_APP_LABELS:
            return get_current_tenant_db_alias()
        if app_label in CENTRAL_APP_LABELS:
            return "default"
        return "default"

    def allow_relation(self, obj1, obj2, **hints):
        app1 = obj1._meta.app_label
        app2 = obj2._meta.app_label

        # Both central or both tenant in the exact same DB alias
        if app1 in CENTRAL_APP_LABELS and app2 in CENTRAL_APP_LABELS:
            return True
        if app1 in TENANT_APP_LABELS and app2 in TENANT_APP_LABELS:
            db1 = obj1._state.db
            db2 = obj2._state.db
            if db1 and db2:
                return db1 == db2
            return True
        # Never allow central <-> tenant foreign keys
        return False

    def allow_migrate(self, db, app_label, model_name=None, **hints):
        if db == "default":
            if app_label in TENANT_APP_LABELS:
                return False
            return True
        # Tenant database alias: only migrate tenant apps
        return app_label in TENANT_APP_LABELS
