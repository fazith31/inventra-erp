"""Strict validation for database identifiers used in DDL statements."""
import re

# Only safe lowercase alphanumeric + underscore identifiers are ever permitted
TENANT_CODE_RE = re.compile(r"^[0-9a-z]{4,16}$")
TENANT_ALIAS_RE = re.compile(r"^tenant_[0-9a-z_]{4,32}$")
TENANT_DB_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{3,60}$")
TENANT_DB_USER_RE = re.compile(r"^[a-z][a-z0-9_]{2,30}$")


def validate_tenant_code(code: str) -> str:
    if not TENANT_CODE_RE.match(code):
        raise ValueError(f"Invalid tenant code identifier: {code!r}")
    return code


def validate_db_alias(alias: str) -> str:
    if alias == "default":
        raise ValueError("Tenant database alias cannot be 'default'.")
    if not TENANT_ALIAS_RE.match(alias):
        raise ValueError(f"Invalid tenant database alias: {alias!r}")
    return alias


def validate_db_name(db_name: str) -> str:
    if not TENANT_DB_NAME_RE.match(db_name):
        raise ValueError(f"Invalid tenant database name: {db_name!r}")
    return db_name


def validate_db_user(db_user: str) -> str:
    if not TENANT_DB_USER_RE.match(db_user):
        raise ValueError(f"Invalid tenant database username: {db_user!r}")
    return db_user
