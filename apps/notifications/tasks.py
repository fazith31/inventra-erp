"""Tenant-safe Celery background tasks.

Every tenant-scoped task receives `company_id`, re-verifies the active company
and TenantDatabase in the central DB, binds `tenant_context(...)`, and guarantees
cleanup in `finally` — ensuring zero cross-tenant leakage in async workers.
"""
import logging
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from apps.billing.models import Subscription
from apps.inventory.services import get_low_stock_products
from apps.tenants.connections import ensure_tenant_connection
from apps.tenants.context import tenant_context
from apps.tenants.models import Company, TenantDatabase

from .models import Notification

logger = logging.getLogger("inventorypro.tasks")


def _open_verified_tenant(company_id: str):
    company = (
        Company.objects.using("default")
        .select_related("tenant_database")
        .filter(id=company_id, status=Company.Status.ACTIVE, is_active=True)
        .first()
    )
    if company is None:
        return None, None
    tdb = getattr(company, "tenant_database", None)
    if tdb is None or tdb.status != TenantDatabase.Status.ACTIVE:
        return None, None
    alias = ensure_tenant_connection(tdb)
    return company, alias


@shared_task(bind=True, max_retries=3, default_retry_delay=30)
def send_notification_email_task(self, *, subject: str, message: str, recipients: list[str]):
    try:
        send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=recipients,
            fail_silently=False,
        )
    except Exception as exc:
        logger.warning("Email task retry triggered: %s", type(exc).__name__)
        raise self.retry(exc=exc)


@shared_task
def check_low_stock_alerts_task(company_id: str) -> int:
    company, alias = _open_verified_tenant(company_id)
    if company is None:
        return 0
    created = 0
    with tenant_context(
        company_id=company.id,
        tenant_code=company.tenant_code,
        company_name=company.name,
        db_alias=alias,
    ):
        for prod in get_low_stock_products():
            Notification.objects.create(
                category=Notification.Category.LOW_STOCK,
                title=f"Low stock alert: {prod.sku}",
                message=(
                    f"{prod.name} ({prod.sku}) is at or below minimum stock level "
                    f"({prod.min_stock_level})."
                ),
                link_url="/inventory/",
            )
            created += 1
    return created


@shared_task
def check_expiring_subscriptions_task(days_ahead: int = 7) -> int:
    cutoff = timezone.now() + timedelta(days=days_ahead)
    expiring = (
        Subscription.objects.using("default")
        .select_related("company", "company__tenant_database", "plan")
        .filter(
            status__in=[Subscription.Status.ACTIVE, Subscription.Status.TRIALING],
            current_period_end__lte=cutoff,
            current_period_end__gt=timezone.now(),
        )
    )
    notified = 0
    for sub in expiring:
        company, alias = _open_verified_tenant(str(sub.company_id))
        if not company:
            continue
        with tenant_context(
            company_id=company.id,
            tenant_code=company.tenant_code,
            company_name=company.name,
            db_alias=alias,
        ):
            Notification.objects.create(
                category=Notification.Category.SUBSCRIPTION_EXPIRY,
                title=f"Subscription expiring soon ({sub.plan.name})",
                message=(
                    f"Your {sub.plan.name} subscription expires on "
                    f"{sub.current_period_end:%Y-%m-%d}. Renew to avoid interruption."
                ),
                link_url="/billing/",
            )
            notified += 1
    return notified
