"""Tenant-aware JWT authentication for Django REST Framework.

Security invariants:
1. Extracts `company_id` exclusively from the cryptographically signed JWT claim.
2. Re-verifies in the central DB that the User, Company, CompanyMembership, and
   TenantDatabase are all active.
3. Rejects any request carrying a conflicting `X-Company-ID` header or
   `company_id` query parameter with HTTP 403 and logs a security audit event.
4. Binds the verified tenant context into `contextvars` for downstream ORM queries.
"""
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import AuthenticationFailed

from apps.tenants.exceptions import TenantAccessDeniedError
from apps.tenants.middleware import record_cross_tenant_block, verify_and_bind_tenant


class TenantJWTAuthentication(JWTAuthentication):
    """JWT authentication that verifies and binds the active tenant database."""

    def authenticate(self, request):
        result = super().authenticate(request)
        if result is None:
            return None

        user, validated_token = result
        request.tenant_company = None
        request.tenant_membership = None
        request.tenant_db = None

        token_company_id = validated_token.get("company_id")
        claimed_company_id = (
            request.headers.get("X-Company-ID")
            or request.GET.get("company_id")
        )

        # Reject spoofed tenant identifiers passed by the client
        if claimed_company_id:
            if not token_company_id or str(claimed_company_id) != str(token_company_id):
                record_cross_tenant_block(
                    request, user, str(claimed_company_id), token_company_id
                )
                raise TenantAccessDeniedError(
                    "Client-supplied company identifier does not match your verified session."
                )

        if token_company_id:
            resolved = verify_and_bind_tenant(user, token_company_id)
            if resolved is None:
                raise AuthenticationFailed(
                    "Your company membership is no longer active or the company is suspended."
                )
            company, tenant_db, membership = resolved
            request.tenant_company = company
            request.tenant_db = tenant_db
            request.tenant_membership = membership

        return user, validated_token


try:
    from drf_spectacular.extensions import OpenApiAuthenticationExtension

    class TenantJWTAuthenticationScheme(OpenApiAuthenticationExtension):
        target_class = "apps.accounts.authentication.TenantJWTAuthentication"
        name = "bearerAuth"

        def get_security_definition(self, auto_schema):
            return {
                "type": "http",
                "scheme": "bearer",
                "bearerFormat": "JWT",
                "description": (
                    "Tenant-scoped JWT issued by /api/v1/auth/login/ or "
                    "/api/v1/auth/register/."
                ),
            }
except ImportError:
    pass
