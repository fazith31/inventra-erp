import uuid

from django.db import models


class Notification(models.Model):
    """In-app notification stored inside each company's isolated tenant database."""

    class Category(models.TextChoices):
        LOW_STOCK = "low_stock", "Low Stock Alert"
        PURCHASE_APPROVAL = "purchase_approval", "Purchase Approval Request"
        PURCHASE_UPDATE = "purchase_update", "Purchase Order Update"
        SALES_UPDATE = "sales_update", "Sales Order Update"
        TRANSFER_UPDATE = "transfer_update", "Warehouse Transfer Update"
        PRODUCTION_UPDATE = "production_update", "Production Update"
        EMPLOYEE_INVITE = "employee_invite", "Employee Invitation"
        SUBSCRIPTION_EXPIRY = "subscription_expiry", "Subscription Expiry"
        PAYMENT_FAILURE = "payment_failure", "Payment Failure"
        ANNOUNCEMENT = "announcement", "Platform Announcement"
        SYSTEM = "system", "System"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Null means visible to all active members of this company workspace
    recipient_user_id = models.UUIDField(null=True, blank=True, db_index=True)
    category = models.CharField(
        max_length=32, choices=Category.choices, default=Category.SYSTEM, db_index=True
    )
    title = models.CharField(max_length=160)
    message = models.TextField()
    link_url = models.CharField(max_length=255, blank=True)
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "notifications_notification"
        ordering = ["-created_at"]
