"""Tenant-only database models (stored inside each company's isolated MySQL DB).

IMPORTANT: No foreign keys point to the central `accounts.User` or `tenants.Company`
tables. Global user references are stored as UUIDField `central_user_id` and verified
through the central platform membership layer.
"""
import hashlib
import secrets
import uuid
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.text import slugify


def hash_invitation_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class Permission(models.Model):
    """Granular tenant-scoped permission codename."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    codename = models.CharField(max_length=100, unique=True, db_index=True)
    name = models.CharField(max_length=150)
    module = models.CharField(max_length=64, db_index=True)
    description = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = "employees_permission"
        ordering = ["module", "codename"]

    def __str__(self) -> str:
        return self.codename


class Role(models.Model):
    """Tenant-specific RBAC role (system default or custom company role)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=120, unique=True)
    description = models.CharField(max_length=255, blank=True)
    is_system = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    permissions = models.ManyToManyField(Permission, blank=True, related_name="roles")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "employees_role"
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class Employee(models.Model):
    """Employee profile inside a single company's isolated tenant database."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Reference to central accounts.User.id — intentionally NOT a ForeignKey
    central_user_id = models.UUIDField(unique=True, db_index=True)
    employee_code = models.CharField(max_length=32, unique=True, blank=True)
    email = models.EmailField(max_length=255, db_index=True)
    full_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=32, blank=True)
    job_title = models.CharField(max_length=120, blank=True)
    department = models.CharField(max_length=120, blank=True)

    role = models.ForeignKey(
        Role, on_delete=models.PROTECT, related_name="employees"
    )
    is_owner = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True, db_index=True)

    joined_at = models.DateTimeField(auto_now_add=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "employees_employee"
        ordering = ["-is_owner", "full_name"]

    def has_perm_codename(self, codename: str) -> bool:
        if not self.is_active:
            return False
        if self.is_owner:
            return True
        if not self.role or not self.role.is_active:
            return False
        return self.role.permissions.filter(codename=codename).exists()

    def __str__(self) -> str:
        return f"{self.full_name} ({self.role.name})"


class EmployeeInvitation(models.Model):
    """Pending invitation for a user to join this company workspace."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        EXPIRED = "expired", "Expired"
        REVOKED = "revoked", "Revoked"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(max_length=255, db_index=True)
    full_name = models.CharField(max_length=150, blank=True)
    role = models.ForeignKey(
        Role, on_delete=models.PROTECT, related_name="invitations"
    )
    invited_by_user_id = models.UUIDField(db_index=True)
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "employees_invitation"
        ordering = ["-created_at"]

    @classmethod
    def issue(cls, *, email: str, full_name: str, role: Role, invited_by_user_id):
        raw_token = secrets.token_urlsafe(32)
        days = getattr(settings, "EMPLOYEE_INVITATION_EXPIRY_DAYS", 7)
        invite = cls.objects.create(
            email=email.strip().lower(),
            full_name=full_name.strip(),
            role=role,
            invited_by_user_id=invited_by_user_id,
            token_hash=hash_invitation_token(raw_token),
            expires_at=timezone.now() + timedelta(days=days),
        )
        return invite, raw_token


class CompanySettings(models.Model):
    """Per-company configuration stored inside its isolated tenant database."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company_name = models.CharField(max_length=200)
    legal_name = models.CharField(max_length=255, blank=True)
    logo = models.ImageField(upload_to="company_logos/", null=True, blank=True)
    address = models.TextField(blank=True)
    email = models.EmailField(max_length=255, blank=True)
    phone = models.CharField(max_length=32, blank=True)
    tax_registration = models.CharField(max_length=64, blank=True)
    currency = models.CharField(max_length=10, default="INR")
    timezone = models.CharField(max_length=64, default="Asia/Kolkata")

    invoice_prefix = models.CharField(max_length=20, default="INV-")
    next_invoice_number = models.PositiveIntegerField(default=1)
    default_tax_rate = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("18.00")
    )
    allow_negative_stock = models.BooleanField(default=False)
    fiscal_year_start_month = models.PositiveSmallIntegerField(default=4)
    preferences = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "employees_company_settings"
        verbose_name = "Company Settings"
        verbose_name_plural = "Company Settings"


class TenantAuditLog(models.Model):
    """Append-only audit trail scoped strictly to a single company's DB."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor_user_id = models.UUIDField(null=True, blank=True, db_index=True)
    actor_email = models.EmailField(max_length=255, blank=True)
    action = models.CharField(max_length=100, db_index=True)
    resource_type = models.CharField(max_length=64, blank=True)
    resource_id = models.CharField(max_length=64, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "employees_audit_log"
        ordering = ["-created_at"]
