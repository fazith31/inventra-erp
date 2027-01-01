import hashlib
import secrets
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin
from django.db import models
from django.utils import timezone

from .managers import UserManager


def hash_token(raw_token: str) -> str:
    """Return SHA-256 hex digest of a raw one-time token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class User(AbstractBaseUser, PermissionsMixin):
    """Global platform user stored exclusively in the Central Platform DB.

    Tenant databases MUST NOT hold foreign keys to this table; they store
    `central_user_id` (UUIDField) and validate access through the platform layer.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True, max_length=255, db_index=True)
    full_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=32, blank=True)

    is_verified = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        db_table = "accounts_user"
        ordering = ["-created_at"]
        verbose_name = "User"
        verbose_name_plural = "Users"

    def __str__(self) -> str:
        return f"{self.full_name} <{self.email}>"


class EmailVerificationToken(models.Model):
    """One-time hashed email verification token."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="verification_tokens"
    )
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "accounts_email_verification_token"

    @classmethod
    def issue(cls, user: User) -> tuple["EmailVerificationToken", str]:
        raw_token = secrets.token_urlsafe(32)
        hours = getattr(settings, "EMAIL_VERIFICATION_EXPIRY_HOURS", 48)
        instance = cls.objects.using("default").create(
            user=user,
            token_hash=hash_token(raw_token),
            expires_at=timezone.now() + timedelta(hours=hours),
        )
        return instance, raw_token

    @property
    def is_valid(self) -> bool:
        return self.used_at is None and self.expires_at > timezone.now()


class PasswordResetToken(models.Model):
    """One-time hashed password reset token."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name="password_reset_tokens"
    )
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "accounts_password_reset_token"

    @classmethod
    def issue(cls, user: User) -> tuple["PasswordResetToken", str]:
        raw_token = secrets.token_urlsafe(32)
        hours = getattr(settings, "PASSWORD_RESET_EXPIRY_HOURS", 2)
        instance = cls.objects.using("default").create(
            user=user,
            token_hash=hash_token(raw_token),
            expires_at=timezone.now() + timedelta(hours=hours),
        )
        return instance, raw_token

    @property
    def is_valid(self) -> bool:
        return self.used_at is None and self.expires_at > timezone.now()


class LoginActivity(models.Model):
    """Security audit log of authentication attempts and company switches."""

    class Status(models.TextChoices):
        SUCCESS = "success", "Success"
        FAILED = "failed", "Failed"
        SWITCHED = "switched", "Company Switched"
        LOGOUT = "logout", "Logout"
        BLOCKED = "blocked", "Cross-Tenant Blocked"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="login_activities",
    )
    email_attempted = models.EmailField(max_length=255, db_index=True)
    company_id = models.UUIDField(null=True, blank=True, db_index=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=512, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, db_index=True)
    reason = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "accounts_login_activity"
        ordering = ["-created_at"]
        verbose_name = "Login Activity"
        verbose_name_plural = "Login Activities"
