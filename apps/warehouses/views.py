from django.db.models import Count
from rest_framework import filters, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.employees.models import TenantAuditLog
from apps.tenants.context import tenant_atomic
from apps.inventory.models import StockBalance, StockMovement
from apps.inventory.serializers import StockBalanceSerializer, StockMovementSerializer
from apps.inventory.services import (
    InventoryError,
    dispatch_warehouse_transfer,
    next_doc_number,
    receive_warehouse_transfer,
)
from apps.tenants.middleware import get_client_ip
from apps.tenants.permissions import require_tenant_permission

from .models import StockTransfer, StockTransferItem, Warehouse, WarehouseAssignment
from .serializers import (
    StockTransferReceiveSerializer,
    StockTransferSerializer,
    WarehouseAssignEmployeeSerializer,
    WarehouseAssignmentSerializer,
    WarehouseSerializer,
)


class WarehouseViewSet(viewsets.ModelViewSet):
    serializer_class = WarehouseSerializer
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["code", "name", "city"]
    ordering_fields = ["code", "name", "created_at"]

    def get_queryset(self):
        return Warehouse.objects.select_related("manager").annotate(
            assigned_count=Count("employee_assignments")
        )

    def get_permissions(self):
        if self.action in ("list", "retrieve", "stock", "movements", "employees"):
            return [require_tenant_permission("warehouses.view")()]
        return [require_tenant_permission("warehouses.manage")()]

    def perform_create(self, serializer):
        from rest_framework.exceptions import PermissionDenied

        from apps.billing.enforcement import check_plan_quota

        allowed, limit = check_plan_quota(
            self.request.tenant_company,
            "max_warehouses",
            Warehouse.objects.filter(is_active=True).count(),
        )
        if not allowed:
            raise PermissionDenied(
                f"Warehouse limit reached ({limit}) for your current plan. Upgrade to add more warehouses."
            )
        serializer.save()

    @action(detail=True, methods=["get"])
    def stock(self, request, pk=None):
        warehouse = self.get_object()
        qs = StockBalance.objects.select_related("product", "product__unit", "warehouse").filter(
            warehouse=warehouse
        )
        page = self.paginate_queryset(qs)
        if page is not None:
            return self.get_paginated_response(StockBalanceSerializer(page, many=True).data)
        return Response(StockBalanceSerializer(qs, many=True).data)

    @action(detail=True, methods=["get"])
    def movements(self, request, pk=None):
        warehouse = self.get_object()
        qs = StockMovement.objects.select_related("product", "warehouse").filter(
            warehouse=warehouse
        )
        page = self.paginate_queryset(qs)
        if page is not None:
            return self.get_paginated_response(StockMovementSerializer(page, many=True).data)
        return Response(StockMovementSerializer(qs, many=True).data)

    @action(detail=True, methods=["get"])
    def employees(self, request, pk=None):
        warehouse = self.get_object()
        assignments = WarehouseAssignment.objects.select_related("employee", "warehouse").filter(
            warehouse=warehouse
        )
        return Response(WarehouseAssignmentSerializer(assignments, many=True).data)

    @action(detail=True, methods=["post"], url_path="assign-employee")
    def assign_employee(self, request, pk=None):
        warehouse = self.get_object()
        serializer = WarehouseAssignEmployeeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        employee = serializer.validated_data["employee"]
        assignment, _ = WarehouseAssignment.objects.get_or_create(
            warehouse=warehouse,
            employee=employee,
            defaults={"assigned_by_user_id": request.user.id},
        )
        return Response(
            WarehouseAssignmentSerializer(assignment).data,
            status=status.HTTP_201_CREATED,
        )


class StockTransferViewSet(viewsets.ModelViewSet):
    serializer_class = StockTransferSerializer
    queryset = (
        StockTransfer.objects.select_related("source_warehouse", "destination_warehouse")
        .prefetch_related("items", "items__product")
        .all()
    )

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [require_tenant_permission("warehouses.view")()]
        return [require_tenant_permission("warehouses.manage")()]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        items_data = serializer.validated_data.pop("items_input", [])
        if not items_data:
            return Response(
                {"success": False, "error": {"items_input": ["Add at least one product line."]}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with tenant_atomic():
            transfer = StockTransfer.objects.create(
                transfer_number=next_doc_number("TRF"),
                created_by_user_id=request.user.id,
                created_by_email=request.user.email,
                **serializer.validated_data,
            )
            for item in items_data:
                StockTransferItem.objects.create(
                    transfer=transfer,
                    product=item["product"],
                    requested_quantity=item["requested_quantity"],
                    notes=item.get("notes", ""),
                )
            TenantAuditLog.objects.create(
                actor_user_id=request.user.id,
                actor_email=request.user.email,
                action="transfer.created",
                resource_type="StockTransfer",
                resource_id=str(transfer.id),
                ip_address=get_client_ip(request),
                metadata={"transfer_number": transfer.transfer_number},
            )
        return Response(
            StockTransferSerializer(transfer).data, status=status.HTTP_201_CREATED
        )

    @action(detail=True, methods=["post"])
    def dispatch_transfer(self, request, pk=None):
        transfer = self.get_object()
        try:
            updated = dispatch_warehouse_transfer(transfer=transfer, actor_user=request.user)
        except InventoryError as exc:
            return Response(
                {"success": False, "error": {"detail": str(exc)}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(StockTransferSerializer(updated).data)

    @action(detail=True, methods=["post"])
    def receive(self, request, pk=None):
        transfer = self.get_object()
        serializer = StockTransferReceiveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            updated = receive_warehouse_transfer(
                transfer=transfer,
                receipts=serializer.validated_data["receipts"],
                actor_user=request.user,
            )
        except InventoryError as exc:
            return Response(
                {"success": False, "error": {"detail": str(exc)}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(StockTransferSerializer(updated).data)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        transfer = self.get_object()
        if transfer.status != StockTransfer.Status.DRAFT:
            return Response(
                {"success": False, "error": {"detail": "Only draft transfers can be cancelled."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        transfer.status = StockTransfer.Status.CANCELLED
        transfer.save(update_fields=["status", "updated_at"])
        return Response(StockTransferSerializer(transfer).data)
