import uuid

from django.conf import settings
from django.db import models
from django.utils.text import slugify


class TenantSequence(models.Model):
    """Atomic sequence counter in Central DB for generating tenant codes (0001, 0002, ...)."""

    name = models.CharField(max_length=50, primary_key=True)
    last_value = models.PositiveBigIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "tenants_sequence"


class Company(models.Model):
    """Registered SaaS tenant company stored in the Central Platform DB."""

    class Status(models.TextChoices):
        PROVISIONING = "provisioning", "Provisioning"
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        FAILED = "failed", "Provisioning Failed"
        ARCHIVED = "archived", "Archived"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant_code = models.CharField(max_length=16, unique=True, db_index=True)
    name = models.CharField(max_length=200)
    legal_name = models.CharField(max_length=255, blank=True)
    slug = models.SlugField(max_length=120, unique=True, db_index=True)

    email = models.EmailField(max_length=255)
    phone = models.CharField(max_length=32, blank=True)
    address = models.TextField(blank=True)
    tax_id = models.CharField(max_length=64, blank=True)
    currency = models.CharField(max_length=10, default="INR")
    timezone = models.CharField(max_length=64, default="Asia/Kolkata")

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PROVISIONING,
        db_index=True,
    )
    is_active = models.BooleanField(default=False)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_companies",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "tenants_company"
        ordering = ["-created_at"]
        verbose_name = "Company"
        verbose_name_plural = "Companies"

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name)[:100] or f"company-{self.tenant_code}"
            candidate = base
            counter = 1
            while Company.objects.using("default").filter(slug=candidate).exclude(pk=self.pk).exists():
                candidate = f"{base}-{counter}"
                counter += 1
            self.slug = candidate
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.name} ({self.tenant_code})"


class TenantDatabase(models.Model):
    """Registry mapping each Company to its isolated MySQL database.

    `encrypted_password` is Fernet-encrypted at rest and NEVER returned by any
    API serializer, template context, or log line.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PROVISIONING = "provisioning", "Provisioning"
        ACTIVE = "active", "Active"
        MIGRATING = "migrating", "Migrating"
        SUSPENDED = "suspended", "Suspended"
        ERROR = "error", "Error"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.OneToOneField(
        Company, on_delete=models.CASCADE, related_name="tenant_database"
    )
    db_alias = models.CharField(max_length=64, unique=True, db_index=True)
    db_name = models.CharField(max_length=64, unique=True, db_index=True)
    db_host = models.CharField(max_length=255, default="127.0.0.1")
    db_port = models.CharField(max_length=16, default="3306")
    db_user = models.CharField(max_length=64)
    encrypted_password = models.TextField(blank=True)
    engine = models.CharField(max_length=128, default="django.db.backends.mysql")
    dedicated_mysql_user = models.BooleanField(default=False)

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        db_index=True,
    )
    schema_version = models.CharField(max_length=64, blank=True)
    last_migrated_at = models.DateTimeField(null=True, blank=True)
    last_health_check_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "tenants_database"
        ordering = ["db_name"]
        verbose_name = "Tenant Database"
        verbose_name_plural = "Tenant Databases"

    def __str__(self) -> str:
        return f"{self.db_name} [{self.status}]"


class CompanyMembership(models.Model):
    """Verified association between a global User and a tenant Company.

    All tenant resolution MUST verify an active row in this table.
    """

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INVITED = "invited", "Invited"
        SUSPENDED = "suspended", "Suspended"
        REVOKED = "revoked", "Revoked"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    company = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name="memberships"
    )
    is_owner = models.BooleanField(default=False)
    role_name = models.CharField(max_length=100, default="Employee")
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
        db_index=True,
    )
    is_default = models.BooleanField(default=False)
    joined_at = models.DateTimeField(auto_now_add=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "tenants_company_membership"
        constraints = [
            models.UniqueConstraint(
                fields=["user", "company"], name="uniq_user_company_membership"
            )
        ]
        ordering = ["-is_default", "joined_at"]
        verbose_name = "Company Membership"
        verbose_name_plural = "Company Memberships"

    def __str__(self) -> str:
        return f"{self.user.email} -> {self.company.tenant_code} ({self.role_name})"
