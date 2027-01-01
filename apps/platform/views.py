from django.db.models import Count
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.tenants.connections import check_tenant_db_health
from apps.tenants.middleware import get_client_ip
from apps.tenants.models import Company
from apps.tenants.permissions import IsSuperAdmin

from .models import PlatformAuditLog
from .serializers import PlatformAuditLogSerializer, SuperAdminCompanySerializer


class SuperAdminCompanyListAPIView(generics.ListAPIView):
    """List registered companies & tenant DB metadata without reading business data."""

    permission_classes = [IsSuperAdmin]
    serializer_class = SuperAdminCompanySerializer

    def get_queryset(self):
        return (
            Company.objects.using("default")
            .select_related("tenant_database")
            .annotate(member_count=Count("memberships"))
            .order_by("-created_at")
        )


class SuperAdminCompanyStatusAPIView(APIView):
    """Activate or suspend a tenant company (audited in PlatformAuditLog)."""

    permission_classes = [IsSuperAdmin]

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    def post(self, request, company_id, action):
        if action not in ("activate", "suspend"):
            return Response(
                {"success": False, "error": {"detail": "Invalid action."}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        company = Company.objects.using("default").filter(id=company_id).first()
        if company is None:
            return Response(
                {"success": False, "error": {"detail": "Company not found."}},
                status=status.HTTP_404_NOT_FOUND,
            )

        if action == "activate":
            company.status = Company.Status.ACTIVE
            company.is_active = True
        else:
            company.status = Company.Status.SUSPENDED
            company.is_active = False
        company.save(using="default", update_fields=["status", "is_active", "updated_at"])

        PlatformAuditLog.objects.using("default").create(
            actor=request.user,
            company_id=company.id,
            action=f"company.{action}d",
            target_type="Company",
            target_id=str(company.id),
            ip_address=get_client_ip(request),
            metadata={"tenant_code": company.tenant_code},
        )
        return Response({"success": True, "status": company.status, "is_active": company.is_active})


class SuperAdminTenantHealthAPIView(APIView):
    """Run live connectivity health checks on all tenant databases."""

    permission_classes = [IsSuperAdmin]

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        companies = Company.objects.using("default").select_related("tenant_database")
        results = []
        for company in companies:
            tdb = getattr(company, "tenant_database", None)
            if tdb:
                health = check_tenant_db_health(tdb, persist=True)
                results.append({"tenant_code": company.tenant_code, "company": company.name, **health})
        return Response({"success": True, "results": results})


class SuperAdminAuditLogListAPIView(generics.ListAPIView):
    permission_classes = [IsSuperAdmin]
    serializer_class = PlatformAuditLogSerializer
    queryset = PlatformAuditLog.objects.using("default").select_related("actor").all()
