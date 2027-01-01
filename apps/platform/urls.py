from django.urls import path

from .views import (
    SuperAdminAuditLogListAPIView,
    SuperAdminCompanyListAPIView,
    SuperAdminCompanyStatusAPIView,
    SuperAdminTenantHealthAPIView,
)

app_name = "saas_platform"

urlpatterns = [
    path("companies/", SuperAdminCompanyListAPIView.as_view(), name="companies"),
    path(
        "companies/<uuid:company_id>/<str:action>/",
        SuperAdminCompanyStatusAPIView.as_view(),
        name="company-status",
    ),
    path("tenant-health/", SuperAdminTenantHealthAPIView.as_view(), name="tenant-health"),
    path("audit-logs/", SuperAdminAuditLogListAPIView.as_view(), name="audit-logs"),
]
