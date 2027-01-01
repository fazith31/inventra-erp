"""Template context processor exposing safe active company metadata (NO DB secrets)."""


def tenant_context_processor(request):
    user = getattr(request, "user", None)
    company = getattr(request, "tenant_company", None)
    membership = getattr(request, "tenant_membership", None)
    memberships = []

    if user is not None and user.is_authenticated:
        from apps.tenants.models import Company, CompanyMembership

        memberships = list(
            CompanyMembership.objects.using("default")
            .select_related("company")
            .filter(
                user=user,
                status=CompanyMembership.Status.ACTIVE,
                company__status=Company.Status.ACTIVE,
                company__is_active=True,
            )
            .order_by("-is_default", "joined_at")
        )

    return {
        "active_company": company,
        "active_membership": membership,
        "user_memberships": memberships,
    }
