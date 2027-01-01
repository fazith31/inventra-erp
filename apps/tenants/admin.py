from django.contrib import admin

from .models import Company, CompanyMembership, TenantDatabase, TenantSequence


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("tenant_code", "name", "slug", "email", "status", "is_active", "created_at")
    list_filter = ("status", "is_active", "currency")
    search_fields = ("tenant_code", "name", "slug", "email")


@admin.register(TenantDatabase)
class TenantDatabaseAdmin(admin.ModelAdmin):
    list_display = (
        "db_name",
        "db_alias",
        "company",
        "status",
        "schema_version",
        "dedicated_mysql_user",
        "last_health_check_at",
    )
    list_filter = ("status", "dedicated_mysql_user")
    search_fields = ("db_name", "db_alias", "company__name")
    # Never display encrypted_password in list/forms by default
    exclude = ("encrypted_password",)
    readonly_fields = ("last_migrated_at", "last_health_check_at", "created_at", "updated_at")


@admin.register(CompanyMembership)
class CompanyMembershipAdmin(admin.ModelAdmin):
    list_display = ("user", "company", "role_name", "is_owner", "status", "is_default", "joined_at")
    list_filter = ("status", "is_owner", "is_default")
    search_fields = ("user__email", "company__name", "company__tenant_code")


@admin.register(TenantSequence)
class TenantSequenceAdmin(admin.ModelAdmin):
    list_display = ("name", "last_value", "updated_at")
