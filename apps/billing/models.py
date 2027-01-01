"""Central DB billing models (NEVER store card numbers, CVV, or UPI credentials)."""
import uuid
from decimal import Decimal

from django.db import models
from django.utils import timezone


class SubscriptionPlan(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=32, unique=True, db_index=True)
    name = models.CharField(max_length=80)
    description = models.TextField(blank=True)

    monthly_price = models.DecimalField(max_digits=10, decimal_places=2)
    annual_price = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=10, default="INR")

    # Configurable quotas (0 = unlimited)
    max_employees = models.PositiveIntegerField(default=5)
    max_warehouses = models.PositiveIntegerField(default=1)
    max_products = models.PositiveIntegerField(default=500)
    max_monthly_transactions = models.PositiveIntegerField(default=1000)

    # Feature entitlements
    has_reports = models.BooleanField(default=True)
    has_manufacturing = models.BooleanField(default=False)
    has_advanced_analytics = models.BooleanField(default=False)

    razorpay_monthly_plan_id = models.CharField(max_length=120, blank=True)
    razorpay_annual_plan_id = models.CharField(max_length=120, blank=True)
    sort_order = models.PositiveSmallIntegerField(default=1)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "billing_subscription_plan"
        ordering = ["sort_order", "monthly_price"]

    def __str__(self) -> str:
        return f"{self.name} ({self.currency} {self.monthly_price}/mo)"


class Subscription(models.Model):
    class Cycle(models.TextChoices):
        MONTHLY = "monthly", "Monthly"
        ANNUAL = "annual", "Annual"

    class Status(models.TextChoices):
        TRIALING = "trialing", "Trialing"
        ACTIVE = "active", "Active"
        PAST_DUE = "past_due", "Past Due"
        CANCELLED = "cancelled", "Cancelled"
        EXPIRED = "expired", "Expired"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.OneToOneField(
        "tenants.Company", on_delete=models.CASCADE, related_name="subscription"
    )
    plan = models.ForeignKey(
        SubscriptionPlan, on_delete=models.PROTECT, related_name="subscriptions"
    )
    billing_cycle = models.CharField(
        max_length=16, choices=Cycle.choices, default=Cycle.MONTHLY
    )
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.TRIALING, db_index=True
    )
    current_period_start = models.DateTimeField(default=timezone.now)
    current_period_end = models.DateTimeField()
    trial_ends_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    auto_renew = models.BooleanField(default=True)

    razorpay_subscription_id = models.CharField(max_length=120, blank=True, db_index=True)
    razorpay_customer_id = models.CharField(max_length=120, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "billing_subscription"
        ordering = ["-created_at"]

    @property
    def is_valid_access(self) -> bool:
        return self.status in (self.Status.TRIALING, self.Status.ACTIVE) and (
            self.current_period_end > timezone.now()
        )

    @property
    def mrr_contribution(self) -> Decimal:
        if self.status != self.Status.ACTIVE:
            return Decimal("0.00")
        if self.billing_cycle == self.Cycle.ANNUAL:
            return (self.plan.annual_price / Decimal("12.00")).quantize(Decimal("0.01"))
        return self.plan.monthly_price


class PaymentRecord(models.Model):
    """Stores Razorpay reference IDs and verification flags ONLY — zero card/UPI secrets."""

    class Status(models.TextChoices):
        CREATED = "created", "Created"
        CAPTURED = "captured", "Captured"
        FAILED = "failed", "Failed"
        REFUNDED = "refunded", "Refunded"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(
        "tenants.Company", on_delete=models.PROTECT, related_name="payment_records"
    )
    subscription = models.ForeignKey(
        Subscription, on_delete=models.SET_NULL, null=True, blank=True, related_name="payments"
    )
    plan = models.ForeignKey(
        SubscriptionPlan, on_delete=models.PROTECT, null=True, blank=True
    )
    billing_cycle = models.CharField(
        max_length=16, choices=Subscription.Cycle.choices, default=Subscription.Cycle.MONTHLY
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=10, default="INR")
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.CREATED, db_index=True
    )

    razorpay_order_id = models.CharField(max_length=120, blank=True, db_index=True)
    razorpay_payment_id = models.CharField(
        max_length=120, null=True, blank=True, unique=True, db_index=True
    )
    razorpay_signature_verified = models.BooleanField(default=False)
    dev_mode = models.BooleanField(default=False)
    description = models.CharField(max_length=255, blank=True)
    failure_reason = models.TextField(blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "billing_payment_record"
        ordering = ["-created_at"]


class WebhookEvent(models.Model):
    """Idempotency ledger for Razorpay webhooks (`event_id` is strictly unique)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    provider = models.CharField(max_length=32, default="razorpay")
    event_id = models.CharField(max_length=150, unique=True, db_index=True)
    event_type = models.CharField(max_length=100, db_index=True)
    payload = models.JSONField(default=dict)
    signature_valid = models.BooleanField(default=False)
    processed = models.BooleanField(default=False)
    processing_error = models.TextField(blank=True)
    received_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "billing_webhook_event"
        ordering = ["-received_at"]
