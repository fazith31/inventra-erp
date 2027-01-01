from django.contrib import admin

from .models import PlatformAuditLog, PlatformConfig


@admin.register(PlatformConfig)
class PlatformConfigAdmin(admin.ModelAdmin):
    list_display = ("key", "description", "updated_at")
    search_fields = ("key", "description")


@admin.register(PlatformAuditLog)
class PlatformAuditLogAdmin(admin.ModelAdmin):
    list_display = ("action", "actor", "company_id", "target_type", "target_id", "ip_address", "created_at")
    list_filter = ("action", "target_type")
    search_fields = ("action", "target_id", "ip_address")
    readonly_fields = [f.name for f in PlatformAuditLog._meta.fields]
