"""Thread-safe and async-safe tenant context management via contextvars.

Every request, Celery task, or management command that accesses tenant models
must bind the verified company and database alias using `tenant_context(...)`,
guaranteeing automatic cleanup even when exceptions occur.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Iterator
from uuid import UUID

from .exceptions import TenantContextMissingError


@dataclass(frozen=True)
class ActiveTenantState:
    company_id: UUID
    tenant_code: str
    company_name: str
    db_alias: str


_current_tenant: ContextVar[ActiveTenantState | None] = ContextVar(
    "inventorypro_current_tenant", default=None
)


def set_current_tenant(
    *, company_id: UUID, tenant_code: str, company_name: str, db_alias: str
):
    """Bind the active tenant context and return the reset token."""
    state = ActiveTenantState(
        company_id=company_id,
        tenant_code=tenant_code,
        company_name=company_name,
        db_alias=db_alias,
    )
    return _current_tenant.set(state)


def reset_current_tenant(token) -> None:
    """Restore the previous tenant context using a ContextVar token."""
    _current_tenant.reset(token)


def clear_current_tenant() -> None:
    """Explicitly clear the active tenant context."""
    _current_tenant.set(None)


def get_current_tenant() -> ActiveTenantState | None:
    """Return the active tenant state or None if running in central context."""
    return _current_tenant.get()


def require_current_tenant() -> ActiveTenantState:
    """Return the active tenant state or fail closed."""
    state = _current_tenant.get()
    if state is None:
        raise TenantContextMissingError(
            "Tenant database operation attempted without an active verified tenant context."
        )
    return state


def get_current_tenant_db_alias() -> str:
    """Return the active tenant database alias or raise TenantContextMissingError."""
    return require_current_tenant().db_alias


def tenant_atomic():
    """Open an atomic transaction scoped strictly to the active tenant DB alias.

    Django's bare `transaction.atomic()` targets `default` (Central Platform DB),
    so every tenant-side write/row-lock MUST use `tenant_atomic()` instead.
    """
    from django.db import transaction

    return transaction.atomic(using=get_current_tenant_db_alias())


@contextmanager
def tenant_context(
    *, company_id: UUID, tenant_code: str, company_name: str, db_alias: str
) -> Iterator[ActiveTenantState]:
    """Context manager that binds a tenant DB alias and always restores prior state."""
    token = set_current_tenant(
        company_id=company_id,
        tenant_code=tenant_code,
        company_name=company_name,
        db_alias=db_alias,
    )
    try:
        yield _current_tenant.get()
    finally:
        reset_current_tenant(token)
