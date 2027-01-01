"""DRF permissions enforcing tenant isolation, RBAC, and Super Admin boundaries."""
from rest_framework.permissions import BasePermission

from apps.employees.models import Employee
from apps.tenants.context import get_current_tenant


class HasVerifiedTenant(BasePermission):
    """Require an authenticated user bound to an active verified company DB."""

    message = "No verified company workspace is active for this request."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and get_current_tenant() is not None
            and getattr(request, "tenant_company", None) is not None
        )


def require_tenant_permission(codename: str):
    """Factory returning a DRF permission class enforcing a tenant RBAC codename."""

    class _TenantPermission(HasVerifiedTenant):
        message = f"You do not have permission '{codename}' in this company."

        def has_permission(self, request, view):
            if not super().has_permission(request, view):
                return False
            employee = (
                Employee.objects.select_related("role")
                .filter(central_user_id=request.user.id, is_active=True)
                .first()
            )
            if employee is None:
                return False
            return employee.has_perm_codename(codename)

    _TenantPermission.__name__ = f"TenantPerm_{codename.replace('.', '_')}"
    return _TenantPermission


class IsSuperAdmin(BasePermission):
    """Restrict platform administration endpoints strictly to SaaS Super Admins."""

    message = "Platform administrator access required."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.is_superuser
        )
