from rest_framework import serializers

from apps.tenants.models import Company
from apps.tenants.serializers import SuperAdminTenantDatabaseSerializer

from .models import PlatformAuditLog


class SuperAdminCompanySerializer(serializers.ModelSerializer):
    """Central platform view of companies (NO access to tenant business tables)."""

    tenant_database = SuperAdminTenantDatabaseSerializer(read_only=True)
    member_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Company
        fields = (
            "id",
            "tenant_code",
            "name",
            "slug",
            "email",
            "currency",
            "status",
            "is_active",
            "member_count",
            "tenant_database",
            "created_at",
        )
        read_only_fields = fields


class PlatformAuditLogSerializer(serializers.ModelSerializer):
    actor_email = serializers.CharField(source="actor.email", read_only=True, default=None)

    class Meta:
        model = PlatformAuditLog
        fields = (
            "id",
            "actor_email",
            "company_id",
            "action",
            "target_type",
            "target_id",
            "ip_address",
            "metadata",
            "created_at",
        )
        read_only_fields = fields
