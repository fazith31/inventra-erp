from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.inventory.services import InventoryError
from apps.tenants.permissions import require_tenant_permission

from .models import BillOfMaterials, ProductionOrder
from .serializers import (
    BillOfMaterialsSerializer,
    ProductionOrderSerializer,
    ProductionOutputInputSerializer,
    ProductionOutputRecordSerializer,
)
from .services import (
    check_material_availability,
    clone_bom_new_version,
    create_bom,
    create_production_order,
    issue_raw_materials,
    record_production_output,
)


class BillOfMaterialsViewSet(viewsets.ModelViewSet):
    serializer_class = BillOfMaterialsSerializer
    queryset = (
        BillOfMaterials.objects.select_related("finished_product")
        .prefetch_related("items", "items__raw_material")
        .all()
    )

    def get_permissions(self):
        from apps.billing.enforcement import require_plan_feature

        plan_perm = require_plan_feature("has_manufacturing")()
        if self.action in ("list", "retrieve"):
            return [plan_perm, require_tenant_permission("manufacturing.view")()]
        return [plan_perm, require_tenant_permission("manufacturing.manage")()]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        items_data = serializer.validated_data.pop("items_input", [])
        try:
            bom = create_bom(
                finished_product=serializer.validated_data["finished_product"],
                name=serializer.validated_data["name"],
                items_data=items_data,
                output_quantity=serializer.validated_data.get("output_quantity", 1),
                expected_wastage_pct=serializer.validated_data.get("expected_wastage_pct", 0),
                labor_cost_per_batch=serializer.validated_data.get("labor_cost_per_batch", 0),
                overhead_cost_per_batch=serializer.validated_data.get("overhead_cost_per_batch", 0),
                notes=serializer.validated_data.get("notes", ""),
                actor_user=request.user,
            )
        except InventoryError as exc:
            return Response({"success": False, "error": {"detail": str(exc)}}, status=400)
        return Response(BillOfMaterialsSerializer(bom).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="new-version")
    def new_version(self, request, pk=None):
        cloned = clone_bom_new_version(bom=self.get_object(), actor_user=request.user)
        return Response(BillOfMaterialsSerializer(cloned).data, status=status.HTTP_201_CREATED)


class ProductionOrderViewSet(viewsets.ModelViewSet):
    serializer_class = ProductionOrderSerializer
    queryset = (
        ProductionOrder.objects.select_related("finished_product", "bom")
        .prefetch_related("materials", "materials__raw_material", "output_records")
        .all()
    )

    def get_permissions(self):
        from apps.billing.enforcement import require_plan_feature

        plan_perm = require_plan_feature("has_manufacturing")()
        if self.action in ("list", "retrieve", "availability"):
            return [plan_perm, require_tenant_permission("manufacturing.view")()]
        return [plan_perm, require_tenant_permission("manufacturing.manage")()]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            order = create_production_order(
                bom=serializer.validated_data["bom"],
                raw_material_warehouse=serializer.validated_data["raw_material_warehouse"],
                finished_goods_warehouse=serializer.validated_data["finished_goods_warehouse"],
                planned_quantity=serializer.validated_data["planned_quantity"],
                scheduled_date=serializer.validated_data.get("scheduled_date"),
                notes=serializer.validated_data.get("notes", ""),
                actor_user=request.user,
            )
        except InventoryError as exc:
            return Response({"success": False, "error": {"detail": str(exc)}}, status=400)
        return Response(ProductionOrderSerializer(order).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"])
    def availability(self, request, pk=None):
        return Response({"materials": check_material_availability(self.get_object())})

    @action(detail=True, methods=["post"], url_path="issue-materials")
    def issue_materials(self, request, pk=None):
        try:
            order = issue_raw_materials(order=self.get_object(), actor_user=request.user)
        except InventoryError as exc:
            return Response({"success": False, "error": {"detail": str(exc)}}, status=400)
        return Response(ProductionOrderSerializer(order).data)

    @action(detail=True, methods=["post"], url_path="record-output")
    def record_output(self, request, pk=None):
        serializer = ProductionOutputInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            out = record_production_output(
                order=self.get_object(),
                good_quantity=serializer.validated_data["good_quantity"],
                wastage_quantity=serializer.validated_data["wastage_quantity"],
                notes=serializer.validated_data.get("notes", ""),
                actor_user=request.user,
            )
        except InventoryError as exc:
            return Response({"success": False, "error": {"detail": str(exc)}}, status=400)
        return Response(ProductionOutputRecordSerializer(out).data, status=status.HTTP_201_CREATED)
