"""Middleware resolving verified tenant context & guaranteeing cleanup.

Security guarantees:
- NEVER trusts tenant IDs, database names, or aliases sent by the frontend.
- For session-authenticated web requests, resolves `active_company_id` from the
  server-side session and re-verifies active `CompanyMembership`, `Company`, and
  `TenantDatabase` in the central DB.
- If a client supplies a conflicting `X-Company-ID` header or `company_id` query
  param on a tenant request, rejects with HTTP 403 and records an audit event.
- Always clears `contextvars` tenant state in a `finally` block.
"""
import logging
from uuid import UUID

from django.http import JsonResponse

from apps.accounts.models import LoginActivity
from apps.platform.models import PlatformAuditLog

from .connections import ensure_tenant_connection
from .context import clear_current_tenant, set_current_tenant
from .models import Company, CompanyMembership, TenantDatabase

logger = logging.getLogger("inventorypro.tenants.middleware")


def get_client_ip(request) -> str | None:
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def verify_and_bind_tenant(user, company_id) -> tuple[Company, TenantDatabase, CompanyMembership] | None:
    """Verify user membership, company status, and tenant DB status; bind context."""
    try:
        company_uuid = UUID(str(company_id))
    except (ValueError, TypeError):
        return None

    membership = (
        CompanyMembership.objects.using("default")
        .select_related("company", "company__tenant_database")
        .filter(
            user=user,
            company_id=company_uuid,
            status=CompanyMembership.Status.ACTIVE,
            company__status=Company.Status.ACTIVE,
            company__is_active=True,
        )
        .first()
    )
    if membership is None:
        return None

    tenant_db = getattr(membership.company, "tenant_database", None)
    if tenant_db is None or tenant_db.status != TenantDatabase.Status.ACTIVE:
        return None

    alias = ensure_tenant_connection(tenant_db)
    set_current_tenant(
        company_id=membership.company.id,
        tenant_code=membership.company.tenant_code,
        company_name=membership.company.name,
        db_alias=alias,
    )
    return membership.company, tenant_db, membership


def record_cross_tenant_block(request, user, claimed_value: str, actual_company_id=None):
    ip = get_client_ip(request)
    LoginActivity.objects.using("default").create(
        user=user if getattr(user, "is_authenticated", False) else None,
        email_attempted=getattr(user, "email", "") or "anonymous",
        company_id=actual_company_id,
        ip_address=ip,
        user_agent=(request.META.get("HTTP_USER_AGENT") or "")[:512],
        status=LoginActivity.Status.BLOCKED,
        reason=f"Cross-tenant claim rejected: {str(claimed_value)[:80]}",
    )
    PlatformAuditLog.objects.using("default").create(
        actor=user if getattr(user, "is_authenticated", False) else None,
        company_id=actual_company_id,
        action="security.cross_tenant_blocked",
        target_type="Request",
        target_id=request.path[:64],
        ip_address=ip,
        metadata={
            "method": request.method,
            "path": request.path,
            "claimed_company": str(claimed_value)[:80],
        },
    )


class TenantResolutionMiddleware:
    """Binds verified tenant context for session-authenticated views and cleans up."""

    EXEMPT_PREFIXES = (
        "/static/",
        "/media/",
        "/admin/",
        "/api/schema/",
        "/api/docs/",
    )

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        clear_current_tenant()
        request.tenant_company = None
        request.tenant_membership = None
        request.tenant_db = None

        path = request.path or "/"
        is_api = path.startswith("/api/")

        try:
            # Skip static/admin/docs; JWT API auth handles its own binding inside DRF
            if not any(path.startswith(prefix) for prefix in self.EXEMPT_PREFIXES):
                user = getattr(request, "user", None)
                if user is not None and user.is_authenticated and not is_api:
                    active_company_id = request.session.get("active_company_id")
                    # Reject spoofed company_id header/query on session-auth views
                    claimed = request.headers.get("X-Company-ID") or request.GET.get("company_id")
                    if claimed and active_company_id and str(claimed) != str(active_company_id):
                        record_cross_tenant_block(request, user, claimed, active_company_id)
                        return JsonResponse(
                            {
                                "success": False,
                                "error": {"detail": "Cross-tenant access attempt blocked."},
                                "status_code": 403,
                            },
                            status=403,
                        )
                    if claimed and not active_company_id:
                        record_cross_tenant_block(request, user, claimed, None)
                        return JsonResponse(
                            {
                                "success": False,
                                "error": {"detail": "Cross-tenant access attempt blocked."},
                                "status_code": 403,
                            },
                            status=403,
                        )

                    if active_company_id:
                        resolved = verify_and_bind_tenant(user, active_company_id)
                        if resolved is not None:
                            company, tenant_db, membership = resolved
                            request.tenant_company = company
                            request.tenant_db = tenant_db
                            request.tenant_membership = membership
                        else:
                            # Membership revoked or company suspended: clear session binding
                            request.session.pop("active_company_id", None)

            return self.get_response(request)
        finally:
            clear_current_tenant()
