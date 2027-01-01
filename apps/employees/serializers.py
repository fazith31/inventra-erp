from rest_framework import serializers

from .models import CompanySettings, Employee, EmployeeInvitation, Permission, Role, TenantAuditLog


class PermissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Permission
        fields = ("id", "codename", "name", "module", "description")
        read_only_fields = fields


class RoleSerializer(serializers.ModelSerializer):
    permissions = PermissionSerializer(many=True, read_only=True)
    permission_codenames = serializers.ListField(
        child=serializers.CharField(), write_only=True, required=False
    )

    class Meta:
        model = Role
        fields = (
            "id",
            "name",
            "slug",
            "description",
            "is_system",
            "is_active",
            "permissions",
            "permission_codenames",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "slug", "is_system", "created_at", "updated_at")

    def create(self, validated_data):
        codenames = validated_data.pop("permission_codenames", [])
        role = Role.objects.create(**validated_data)
        if codenames:
            perms = Permission.objects.filter(codename__in=codenames)
            role.permissions.set(perms)
        return role

    def update(self, instance, validated_data):
        codenames = validated_data.pop("permission_codenames", None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if codenames is not None:
            perms = Permission.objects.filter(codename__in=codenames)
            instance.permissions.set(perms)
        return instance


class EmployeeSerializer(serializers.ModelSerializer):
    role_name = serializers.CharField(source="role.name", read_only=True)

    class Meta:
        model = Employee
        fields = (
            "id",
            "central_user_id",
            "employee_code",
            "email",
            "full_name",
            "phone",
            "job_title",
            "department",
            "role",
            "role_name",
            "is_owner",
            "is_active",
            "joined_at",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "central_user_id",
            "email",
            "is_owner",
            "joined_at",
            "created_at",
            "updated_at",
        )


class EmployeeCreateSerializer(serializers.Serializer):
    """Add an employee to the current tenant DB + create central User/membership if needed."""

    email = serializers.EmailField()
    full_name = serializers.CharField(max_length=150)
    phone = serializers.CharField(max_length=32, required=False, allow_blank=True, default="")
    job_title = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    department = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    employee_code = serializers.CharField(max_length=32, required=False, allow_blank=True, default="")
    role = serializers.PrimaryKeyRelatedField(queryset=Role.objects.filter(is_active=True))
    password = serializers.CharField(write_only=True, required=False, min_length=8)


class EmployeeInvitationSerializer(serializers.ModelSerializer):
    role_name = serializers.CharField(source="role.name", read_only=True)

    class Meta:
        model = EmployeeInvitation
        fields = ("id", "email", "full_name", "role", "role_name", "status", "expires_at", "created_at")
        read_only_fields = ("id", "status", "expires_at", "created_at")


class CompanySettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = CompanySettings
        fields = (
            "id",
            "company_name",
            "legal_name",
            "logo",
            "address",
            "email",
            "phone",
            "tax_registration",
            "currency",
            "timezone",
            "invoice_prefix",
            "next_invoice_number",
            "default_tax_rate",
            "allow_negative_stock",
            "fiscal_year_start_month",
            "preferences",
            "updated_at",
        )
        read_only_fields = ("id", "updated_at")

    def validate_logo(self, value):
        if value is None:
            return value
        if value.size > 5 * 1024 * 1024:
            raise serializers.ValidationError("Company logo must be 5 MB or smaller.")
        name_lower = (value.name or "").lower()
        if not name_lower.endswith((".jpg", ".jpeg", ".png", ".webp")):
            raise serializers.ValidationError("Allowed logo formats: JPG, JPEG, PNG, WEBP.")
        return value


class TenantAuditLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = TenantAuditLog
        fields = (
            "id",
            "actor_user_id",
            "actor_email",
            "action",
            "resource_type",
            "resource_id",
            "ip_address",
            "metadata",
            "created_at",
        )
        read_only_fields = fields
