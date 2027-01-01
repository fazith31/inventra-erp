"""Thread-safe runtime management of per-tenant Django DB connections."""
import logging
import threading

from django.conf import settings
from django.db import connections
from django.utils import timezone

from .crypto import decrypt_secret
from .exceptions import TenantUnavailableError
from .validators import validate_db_alias, validate_db_name

logger = logging.getLogger("inventorypro.tenants.connections")

_REGISTRY_LOCK = threading.Lock()


def build_tenant_db_config(tenant_db, *, password_override: str | None = None) -> dict:
    """Build a Django database configuration dictionary for a TenantDatabase."""
    validate_db_alias(tenant_db.db_alias)
    validate_db_name(tenant_db.db_name)

    password = (
        password_override
        if password_override is not None
        else decrypt_secret(tenant_db.encrypted_password)
    )

    return {
        "ENGINE": tenant_db.engine or "django.db.backends.mysql",
        "NAME": tenant_db.db_name,
        "USER": tenant_db.db_user,
        "PASSWORD": password,
        "HOST": tenant_db.db_host,
        "PORT": str(tenant_db.db_port),
        "ATOMIC_REQUESTS": False,
        "AUTOCOMMIT": True,
        "CONN_MAX_AGE": getattr(settings, "TENANT_DB_CONN_MAX_AGE", 60),
        "CONN_HEALTH_CHECKS": True,
        "TIME_ZONE": None,
        "OPTIONS": {
            "charset": "utf8mb4",
            "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
        },
        "TEST": {
            "CHARSET": "utf8mb4",
            "COLLATION": "utf8mb4_unicode_ci",
            "MIRROR": None,
        },
    }


def register_tenant_connection(
    tenant_db, *, password_override: str | None = None, force_refresh: bool = False
) -> str:
    """Thread-safely register a tenant database alias into Django's connection handler."""
    alias = validate_db_alias(tenant_db.db_alias)

    with _REGISTRY_LOCK:
        if alias in connections.databases and not force_refresh:
            return alias

        if alias in connections.databases and force_refresh:
            try:
                connections[alias].close()
            except Exception:
                pass

        config = build_tenant_db_config(tenant_db, password_override=password_override)
        connections.databases[alias] = config
        settings.DATABASES[alias] = config
        # Ensure connection handler picks up updated dict cleanly
        if hasattr(connections._connections, alias):
            try:
                delattr(connections._connections, alias)
            except AttributeError:
                pass

    return alias


def ensure_tenant_connection(tenant_db) -> str:
    """Ensure the tenant DB alias is registered and return the alias."""
    if tenant_db.status not in ("active", "migrating", "provisioning"):
        raise TenantUnavailableError(
            f"Tenant database is not active (status={tenant_db.status})."
        )
    return register_tenant_connection(tenant_db)


def close_tenant_connection(alias: str) -> None:
    """Close and drop the active connection object for a tenant alias."""
    try:
        if alias in connections.databases:
            connections[alias].close()
    except Exception:
        logger.warning("Error closing tenant connection %s", alias)


def check_tenant_db_health(tenant_db, *, persist: bool = True) -> dict:
    """Run a lightweight SELECT 1 health check against a tenant database."""
    result = {
        "db_alias": tenant_db.db_alias,
        "db_name": tenant_db.db_name,
        "healthy": False,
        "error": "",
    }
    try:
        alias = register_tenant_connection(tenant_db)
        with connections[alias].cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        result["healthy"] = True
        if persist:
            tenant_db.last_health_check_at = timezone.now()
            tenant_db.last_error = ""
            tenant_db.save(
                using="default", update_fields=["last_health_check_at", "last_error", "updated_at"]
            )
    except Exception as exc:
        error_msg = f"{type(exc).__name__}: Database health check failed."
        result["error"] = error_msg
        logger.warning("Tenant health check failed for %s: %s", tenant_db.db_alias, type(exc).__name__)
        if persist:
            tenant_db.last_health_check_at = timezone.now()
            tenant_db.last_error = error_msg
            tenant_db.save(
                using="default", update_fields=["last_health_check_at", "last_error", "updated_at"]
            )
    return result
