from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.billing.enforcement import require_plan_feature
from apps.tenants.permissions import require_tenant_permission

from .models import ReportJob
from .services import stream_report_response


class ReportExportAPIView(APIView):
    """Export any of the 10 tenant-scoped ERP reports in CSV, Excel, or PDF."""

    permission_classes = [
        require_plan_feature("has_reports"),
        require_tenant_permission("reports.export"),
    ]

    @extend_schema(responses=OpenApiTypes.BINARY)
    def get(self, request, report_type: str):
        fmt = (
            request.query_params.get("format")
            or request.query_params.get("export_format")
            or "csv"
        ).lower()
        valid_types = {c[0] for c in ReportJob.ReportType.choices}
        valid_formats = {c[0] for c in ReportJob.ExportFormat.choices}
        if report_type not in valid_types:
            return Response(
                {"success": False, "error": {"detail": f"Unknown report type '{report_type}'."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if fmt not in valid_formats:
            return Response(
                {"success": False, "error": {"detail": "Supported formats: csv, xlsx, pdf."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        filters = {
            "start_date": request.query_params.get("start_date") or "",
            "end_date": request.query_params.get("end_date") or "",
        }
        ReportJob.objects.create(
            report_type=report_type,
            export_format=fmt,
            filters=filters,
            status=ReportJob.Status.COMPLETED,
            requested_by_user_id=request.user.id,
            requested_by_email=request.user.email,
        )
        return stream_report_response(report_type, fmt, filters)
