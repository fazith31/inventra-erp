"""Automatic tenant MySQL database provisioning, migration, and seeding."""
import logging
import secrets

import MySQLdb
from django.conf import settings
from django.core.management import call_command
from django.db import transaction
from django.utils import timezone

from apps.platform.models import PlatformAuditLog

from .connections import close_tenant_connection, register_tenant_connection
from .context import tenant_context
from .crypto import encrypt_secret
from .exceptions import TenantProvisioningError
from .models import Company, CompanyMembership, TenantDatabase, TenantSequence
from .validators import validate_db_alias, validate_db_name, validate_db_user

logger = logging.getLogger("inventorypro.tenants.provisioning")


def _next_tenant_code() -> str:
    """Atomically allocate the next sequential 4-digit (or wider) tenant code."""
    with transaction.atomic(using="default"):
        seq, _ = TenantSequence.objects.using("default").select_for_update().get_or_create(
            name="tenant_code", defaults={"last_value": 0}
        )
        seq.last_value += 1
        seq.save(using="default", update_fields=["last_value", "updated_at"])
        return f"{seq.last_value:04d}"


def _get_provisioning_connection():
    """Open a direct MySQL admin connection for CREATE/DROP DATABASE operations."""
    return MySQLdb.connect(
        host=settings.TENANT_PROVISION_DB_HOST,
        port=int(settings.TENANT_PROVISION_DB_PORT),
        user=settings.TENANT_PROVISION_DB_USER,
        passwd=settings.TENANT_PROVISION_DB_PASSWORD,
        charset="utf8mb4",
        autocommit=True,
    )


def _create_mysql_database_and_user(
    *, db_name: str, db_user: str | None = None, db_password: str | None = None
) -> None:
    """Create the isolated tenant database (and optional least-privilege user)."""
    validate_db_name(db_name)
    create_user = getattr(settings, "TENANT_CREATE_MYSQL_USER", False) and bool(db_user)
    user_host = getattr(settings, "TENANT_MYSQL_USER_HOST", "localhost")

    conn = _get_provisioning_connection()
    try:
        with conn.cursor() as cursor:
            # Identifiers are strictly regex-validated before quoting with backticks
            cursor.execute(
                f"CREATE DATABASE `{db_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
            if create_user:
                validate_db_user(db_user)
                cursor.execute(
                    f"CREATE USER %s@%s IDENTIFIED BY %s",
                    (db_user, user_host, db_password),
                )
                cursor.execute(
                    f"GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, INDEX, "
                    f"DROP, REFERENCES, LOCK TABLES, CREATE TEMPORARY TABLES "
                    f"ON `{db_name}`.* TO %s@%s",
                    (db_user, user_host),
                )
                cursor.execute("FLUSH PRIVILEGES")
    finally:
        conn.close()


def _drop_mysql_database_and_user(*, db_name: str, db_user: str | None = None) -> None:
    """Best-effort cleanup if tenant provisioning fails mid-flight."""
    try:
        validate_db_name(db_name)
    except ValueError:
        return
    user_host = getattr(settings, "TENANT_MYSQL_USER_HOST", "localhost")
    try:
        conn = _get_provisioning_connection()
        try:
            with conn.cursor() as cursor:
                cursor.execute(f"DROP DATABASE IF EXISTS `{db_name}`")
                if db_user:
                    validate_db_user(db_user)
                    cursor.execute("DROP USER IF EXISTS %s@%s", (db_user, user_host))
                    cursor.execute("FLUSH PRIVILEGES")
        finally:
            conn.close()
    except Exception:
        logger.exception("Failed rollback cleanup for tenant database %s", db_name)


def provision_company_tenant(
    *,
    owner,
    company_name: str,
    company_email: str,
    legal_name: str = "",
    phone: str = "",
    address: str = "",
    tax_id: str = "",
    currency: str = "INR",
    company_timezone: str = "Asia/Kolkata",
    ip_address: str | None = None,
    db_name_override: str | None = None,
) -> tuple[Company, TenantDatabase, CompanyMembership]:
    """End-to-end provisioning of a brand-new tenant company and isolated MySQL DB.

    Steps:
    1. Allocate unique tenant_code (0001, 0002, ...).
    2. Create central `Company` (status=provisioning) and `TenantDatabase` records.
    3. Create isolated MySQL database `erp_tenant_XXXX` (+ optional dedicated DB user).
    4. Encrypt DB credentials with Fernet and register connection dynamically.
    5. Run tenant-only Django migrations on the new database alias.
    6. Seed default permissions, system roles, company settings, owner Employee, and audit log.
    7. Mark Company & TenantDatabase active and create verified CompanyMembership.
    """
    from apps.employees.seed import seed_new_tenant

    tenant_code = _next_tenant_code()
    prefix = getattr(settings, "TENANT_DB_PREFIX", "erp_tenant_")
    db_name = validate_db_name(db_name_override or f"{prefix}{tenant_code}")
    db_alias = validate_db_alias(f"tenant_{tenant_code}")

    use_dedicated_user = getattr(settings, "TENANT_CREATE_MYSQL_USER", False)
    if use_dedicated_user:
        db_user = validate_db_user(f"erp_u_{tenant_code}")
        raw_db_password = secrets.token_urlsafe(24)
    else:
        db_user = settings.TENANT_PROVISION_DB_USER
        raw_db_password = settings.TENANT_PROVISION_DB_PASSWORD

    company = Company.objects.using("default").create(
        tenant_code=tenant_code,
        name=company_name.strip(),
        legal_name=(legal_name or company_name).strip(),
        email=company_email.strip().lower(),
        phone=phone.strip(),
        address=address.strip(),
        tax_id=tax_id.strip(),
        currency=currency.strip().upper() or "INR",
        timezone=company_timezone.strip() or "Asia/Kolkata",
        status=Company.Status.PROVISIONING,
        is_active=False,
        created_by=owner,
    )

    tenant_db = TenantDatabase.objects.using("default").create(
        company=company,
        db_alias=db_alias,
        db_name=db_name,
        db_host=settings.TENANT_PROVISION_DB_HOST,
        db_port=str(settings.TENANT_PROVISION_DB_PORT),
        db_user=db_user,
        encrypted_password=encrypt_secret(raw_db_password),
        dedicated_mysql_user=use_dedicated_user,
        status=TenantDatabase.Status.PROVISIONING,
    )

    db_created = False
    try:
        logger.info("Provisioning tenant DB %s for company %s", db_name, company.tenant_code)
        _create_mysql_database_and_user(
            db_name=db_name,
            db_user=db_user if use_dedicated_user else None,
            db_password=raw_db_password if use_dedicated_user else None,
        )
        db_created = True

        register_tenant_connection(
            tenant_db, password_override=raw_db_password, force_refresh=True
        )

        # Migrate strictly TENANT_APPS (enforced by TenantDatabaseRouter.allow_migrate)
        call_command("migrate", database=db_alias, interactive=False, verbosity=0)

        # Seed default permissions, system roles, company settings & initial owner employee
        from apps.inventory.seed import seed_default_inventory_metadata
        from apps.warehouses.seed import seed_default_warehouse

        with tenant_context(
            company_id=company.id,
            tenant_code=company.tenant_code,
            company_name=company.name,
            db_alias=db_alias,
        ):
            owner_employee = seed_new_tenant(company=company, owner=owner)
            seed_default_warehouse(company=company, owner_employee=owner_employee)
            seed_default_inventory_metadata()

        now = timezone.now()
        tenant_db.status = TenantDatabase.Status.ACTIVE
        tenant_db.schema_version = "phase1_v1"
        tenant_db.last_migrated_at = now
        tenant_db.last_health_check_at = now
        tenant_db.last_error = ""
        tenant_db.save(
            using="default",
            update_fields=[
                "status",
                "schema_version",
                "last_migrated_at",
                "last_health_check_at",
                "last_error",
                "updated_at",
            ],
        )

        company.status = Company.Status.ACTIVE
        company.is_active = True
        company.save(using="default", update_fields=["status", "is_active", "updated_at"])

        has_existing = CompanyMembership.objects.using("default").filter(
            user=owner, status=CompanyMembership.Status.ACTIVE
        ).exists()

        membership = CompanyMembership.objects.using("default").create(
            user=owner,
            company=company,
            is_owner=True,
            role_name="Company Owner",
            status=CompanyMembership.Status.ACTIVE,
            is_default=not has_existing,
        )

        PlatformAuditLog.objects.using("default").create(
            actor=owner,
            company_id=company.id,
            action="company.provisioned",
            target_type="Company",
            target_id=str(company.id),
            ip_address=ip_address,
            metadata={
                "tenant_code": company.tenant_code,
                "company_name": company.name,
                "db_name": db_name,
                "dedicated_mysql_user": use_dedicated_user,
            },
        )
        logger.info("Successfully provisioned tenant %s (%s)", company.tenant_code, db_name)
        return company, tenant_db, membership

    except Exception as exc:
        sanitized = f"{type(exc).__name__}: {str(exc)[:300]}"
        logger.exception("Provisioning failed for company %s: %s", company.tenant_code, sanitized)

        close_tenant_connection(db_alias)
        if db_created:
            _drop_mysql_database_and_user(
                db_name=db_name,
                db_user=db_user if use_dedicated_user else None,
            )

        tenant_db.status = TenantDatabase.Status.ERROR
        tenant_db.last_error = sanitized
        tenant_db.save(using="default", update_fields=["status", "last_error", "updated_at"])

        company.status = Company.Status.FAILED
        company.is_active = False
        company.save(using="default", update_fields=["status", "is_active", "updated_at"])

        PlatformAuditLog.objects.using("default").create(
            actor=owner,
            company_id=company.id,
            action="company.provisioning_failed",
            target_type="Company",
            target_id=str(company.id),
            ip_address=ip_address,
            metadata={"tenant_code": company.tenant_code, "error_type": type(exc).__name__},
        )
        raise TenantProvisioningError(
            "Unable to provision company workspace database. Please contact support."
        ) from exc
