from rest_framework import status
from rest_framework.exceptions import APIException


class TenantContextMissingError(RuntimeError):
    """Raised when code accesses a tenant model without an active tenant context.

    Fail-closed design prevents accidentally querying the central database
    or another company's database.
    """


class TenantAccessDeniedError(APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "Cross-tenant access or unverified company context is forbidden."
    default_code = "tenant_access_denied"


class TenantUnavailableError(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "Tenant database is currently unavailable."
    default_code = "tenant_unavailable"


class TenantProvisioningError(RuntimeError):
    """Raised when automatic provisioning of a tenant database fails."""


def api_exception_handler(exc, context):
    """Consistent error envelope for DRF API responses without leaking secrets."""
    from rest_framework.views import exception_handler as drf_exception_handler

    if isinstance(exc, TenantContextMissingError):
        exc = TenantAccessDeniedError("No verified active company context found.")
    response = drf_exception_handler(exc, context)
    if response is not None:
        response.data = {
            "success": False,
            "error": response.data,
            "status_code": response.status_code,
        }
    return response
