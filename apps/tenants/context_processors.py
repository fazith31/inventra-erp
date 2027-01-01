"""Template context processor exposing safe active company metadata (NO DB secrets)."""
from django.db.models import Q


def tenant_context_processor(request):
    user = getattr(request, "user", None)
    company = getattr(request, "tenant_company", None)
    membership = getattr(request, "tenant_membership", None)
    memberships = []
    unread_notification_count = 0

    if user is not None and user.is_authenticated:
        from apps.tenants.context import get_current_tenant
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

        if company is not None and get_current_tenant() is not None:
            try:
                from apps.notifications.models import Notification

                unread_notification_count = Notification.objects.filter(is_read=False).filter(
                    Q(recipient_user_id__isnull=True) | Q(recipient_user_id=user.id)
                ).count()
            except Exception:
                unread_notification_count = 0

    return {
        "active_company": company,
        "active_membership": membership,
        "user_memberships": memberships,
        "unread_notification_count": unread_notification_count,
    }
