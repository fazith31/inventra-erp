from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.billing.enforcement import require_plan_feature
from apps.tenants.permissions import require_tenant_permission

from .services import get_full_analytics_dashboard


class AnalyticsDashboardAPIView(APIView):
    permission_classes = [
        require_plan_feature("has_advanced_analytics"),
        require_tenant_permission("analytics.view"),
    ]

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        data = get_full_analytics_dashboard(
            start_date=request.query_params.get("start_date") or None,
            end_date=request.query_params.get("end_date") or None,
            warehouse_id=request.query_params.get("warehouse") or None,
            category_id=request.query_params.get("category") or None,
            product_id=request.query_params.get("product") or None,
        )
        return Response({"success": True, **data})
