from rest_framework import serializers

from .models import Company, TenantDatabase


class TenantCompanyDetailSerializer(serializers.ModelSerializer):
    """Public-safe company metadata (NEVER exposes database credentials)."""

    tenant_status = serializers.SerializerMethodField()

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
            "address",
            "tax_id",
            "currency",
            "timezone",
            "status",
            "tenant_status",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields

    def get_tenant_status(self, obj):
        tdb = getattr(obj, "tenant_database", None)
        return tdb.status if tdb else "unprovisioned"


class SuperAdminTenantDatabaseSerializer(serializers.ModelSerializer):
    """Tenant DB health overview for Super Admin (zero passwords or connection strings)."""

    class Meta:
        model = TenantDatabase
        fields = (
            "db_name",
            "status",
            "schema_version",
            "dedicated_mysql_user",
            "last_migrated_at",
            "last_health_check_at",
            "last_error",
        )
        read_only_fields = fields
