from datetime import date

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.billing.enforcement import require_plan_feature
from apps.tenants.permissions import require_tenant_permission

from .services import get_full_analytics_dashboard


def _parse_iso_date(raw: str | None, param_name: str):
    if not raw:
        return None, None
    try:
        return date.fromisoformat(raw), None
    except ValueError:
        return None, f"Invalid '{param_name}' format. Expected YYYY-MM-DD."


class AnalyticsDashboardAPIView(APIView):
    permission_classes = [
        require_plan_feature("has_advanced_analytics"),
        require_tenant_permission("analytics.view"),
    ]

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        start_date, err = _parse_iso_date(request.query_params.get("start_date"), "start_date")
        if err:
            return Response({"success": False, "error": {"detail": err}}, status=status.HTTP_400_BAD_REQUEST)
        end_date, err = _parse_iso_date(request.query_params.get("end_date"), "end_date")
        if err:
            return Response({"success": False, "error": {"detail": err}}, status=status.HTTP_400_BAD_REQUEST)
        data = get_full_analytics_dashboard(
            start_date=start_date,
            end_date=end_date,
            warehouse_id=request.query_params.get("warehouse") or None,
            category_id=request.query_params.get("category") or None,
            product_id=request.query_params.get("product") or None,
        )
        return Response({"success": True, **data})
