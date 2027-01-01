from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    CompanySettingsAPIView,
    EmployeeInvitationViewSet,
    EmployeeViewSet,
    PermissionListAPIView,
    RoleViewSet,
    TenantAuditLogListAPIView,
)

app_name = "employees"

router = DefaultRouter()
router.register("staff", EmployeeViewSet, basename="staff")
router.register("roles", RoleViewSet, basename="roles")
router.register("invitations", EmployeeInvitationViewSet, basename="invitations")

urlpatterns = [
    path("permissions/", PermissionListAPIView.as_view(), name="permissions"),
    path("settings/", CompanySettingsAPIView.as_view(), name="settings"),
    path("audit-logs/", TenantAuditLogListAPIView.as_view(), name="audit-logs"),
    path("", include(router.urls)),
]
