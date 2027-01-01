"""Tenant-scoped JWT token creation using Simple JWT.

Tokens include `company_id` and `tenant_code` ONLY — never database names,
aliases, hosts, or credentials. Every request re-verifies the user's active
`CompanyMembership` in the central database.
"""
from rest_framework_simplejwt.tokens import RefreshToken


def build_tenant_tokens(*, user, company=None) -> dict:
    """Issue a fresh access + refresh JWT pair bound to a verified company."""
    refresh = RefreshToken.for_user(user)
    refresh["email"] = user.email
    refresh["is_superuser"] = user.is_superuser
    if company is not None:
        refresh["company_id"] = str(company.id)
        refresh["tenant_code"] = company.tenant_code
        refresh["company_name"] = company.name
    return {
        "refresh": str(refresh),
        "access": str(refresh.access_token),
    }
