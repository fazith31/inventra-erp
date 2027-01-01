from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from apps.tenants.models import Company, CompanyMembership

from .models import LoginActivity, User


class UserSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("id", "email", "full_name", "phone", "is_verified", "is_superuser", "created_at")
        read_only_fields = fields


class CompanySummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Company
        fields = (
            "id",
            "tenant_code",
            "name",
            "legal_name",
            "slug",
            "email",
            "phone",
            "currency",
            "timezone",
            "status",
            "created_at",
        )
        read_only_fields = fields


class MembershipSummarySerializer(serializers.ModelSerializer):
    company = CompanySummarySerializer(read_only=True)

    class Meta:
        model = CompanyMembership
        fields = ("id", "company", "is_owner", "role_name", "status", "is_default", "joined_at")
        read_only_fields = fields


class CompanyRegistrationSerializer(serializers.Serializer):
    """Validates company signup + initial owner user creation."""

    # Owner user details
    full_name = serializers.CharField(max_length=150)
    email = serializers.EmailField(max_length=255)
    phone = serializers.CharField(max_length=32, required=False, allow_blank=True, default="")
    password = serializers.CharField(write_only=True, min_length=8)
    password_confirm = serializers.CharField(write_only=True, min_length=8)

    # Company details
    company_name = serializers.CharField(max_length=200)
    legal_name = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    company_email = serializers.EmailField(max_length=255, required=False, allow_blank=True)
    company_phone = serializers.CharField(max_length=32, required=False, allow_blank=True, default="")
    address = serializers.CharField(required=False, allow_blank=True, default="")
    tax_id = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")
    currency = serializers.CharField(max_length=10, required=False, default="INR")
    timezone = serializers.CharField(max_length=64, required=False, default="Asia/Kolkata")

    def validate_email(self, value):
        normalized = value.strip().lower()
        if User.objects.using("default").filter(email=normalized).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return normalized

    def validate(self, attrs):
        if attrs["password"] != attrs["password_confirm"]:
            raise serializers.ValidationError({"password_confirm": "Passwords do not match."})
        validate_password(attrs["password"])
        if not attrs.get("company_email"):
            attrs["company_email"] = attrs["email"]
        return attrs


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)
    company_slug = serializers.SlugField(required=False, allow_blank=True)

    def validate(self, attrs):
        email = attrs["email"].strip().lower()
        password = attrs["password"]
        user = authenticate(username=email, password=password)
        if user is None:
            raise serializers.ValidationError("Invalid email or password.")
        if not user.is_active:
            raise serializers.ValidationError("This account has been deactivated.")
        attrs["user"] = user
        return attrs


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField()


class SwitchCompanySerializer(serializers.Serializer):
    company_id = serializers.UUIDField()


class TokenRefreshWithTenantSerializer(serializers.Serializer):
    refresh = serializers.CharField()


class EmailVerificationSerializer(serializers.Serializer):
    token = serializers.CharField()


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    token = serializers.CharField()
    new_password = serializers.CharField(write_only=True, min_length=8)
    new_password_confirm = serializers.CharField(write_only=True, min_length=8)

    def validate(self, attrs):
        if attrs["new_password"] != attrs["new_password_confirm"]:
            raise serializers.ValidationError(
                {"new_password_confirm": "Passwords do not match."}
            )
        validate_password(attrs["new_password"])
        return attrs


class LoginActivitySerializer(serializers.ModelSerializer):
    class Meta:
        model = LoginActivity
        fields = ("id", "email_attempted", "company_id", "ip_address", "status", "reason", "created_at")
        read_only_fields = fields
