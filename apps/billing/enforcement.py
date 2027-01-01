"""Subscription plan entitlement & quota enforcement helpers."""
from rest_framework.permissions import BasePermission

from .models import Subscription


def get_company_subscription(company) -> Subscription | None:
    if company is None:
        return None
    return (
        Subscription.objects.using("default")
        .select_related("plan")
        .filter(company=company)
        .first()
    )


def has_plan_feature(company, feature_flag: str) -> bool:
    """Check whether the company's active subscription enables a feature flag.

    Valid flags: 'has_reports', 'has_manufacturing', 'has_advanced_analytics'.
    """
    sub = get_company_subscription(company)
    if sub is None:
        # Grace default during initial onboarding before plan checkout
        return True
    if not sub.is_valid_access:
        return False
    return bool(getattr(sub.plan, feature_flag, False))


def check_plan_quota(company, quota_field: str, current_count: int) -> tuple[bool, int]:
    """Return (allowed, max_limit). Limit 0 means unlimited."""
    sub = get_company_subscription(company)
    if sub is None:
        return True, 0
    if not sub.is_valid_access:
        return False, 0
    limit = getattr(sub.plan, quota_field, 0)
    if limit == 0:
        return True, 0
    return current_count < limit, limit


def require_plan_feature(feature_flag: str):
    class _PlanFeaturePermission(BasePermission):
        message = f"Your current subscription plan does not include '{feature_flag}'."

        def has_permission(self, request, view):
            return has_plan_feature(getattr(request, "tenant_company", None), feature_flag)

    _PlanFeaturePermission.__name__ = f"PlanFeature_{feature_flag}"
    return _PlanFeaturePermission
