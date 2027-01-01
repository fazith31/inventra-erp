from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, generics, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.inventory.services import InventoryError
from apps.tenants.permissions import require_tenant_permission

from .models import GoodsReceipt, PurchaseOrder, SupplierPayment
from .serializers import (
    GoodsReceiptCreateSerializer,
    GoodsReceiptSerializer,
    PurchaseOrderSerializer,
    SupplierPaymentSerializer,
)
from .services import (
    approve_purchase_order,
    create_purchase_order,
    post_goods_receipt,
    record_supplier_payment,
    reject_purchase_order,
    submit_po_for_approval,
)


class PurchaseOrderViewSet(viewsets.ModelViewSet):
    serializer_class = PurchaseOrderSerializer
    queryset = (
        PurchaseOrder.objects.select_related("supplier", "warehouse")
        .prefetch_related("items", "items__product")
        .all()
    )
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["supplier", "warehouse", "status"]
    search_fields = ["po_number", "supplier__name"]
    ordering_fields = ["order_date", "grand_total", "created_at"]

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [require_tenant_permission("purchases.view")()]
        if self.action in ("approve", "reject"):
            return [require_tenant_permission("purchases.approve")()]
        return [require_tenant_permission("purchases.create")()]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        items_data = serializer.validated_data.pop("items_input", [])
        try:
            po = create_purchase_order(
                supplier=serializer.validated_data["supplier"],
                warehouse=serializer.validated_data["warehouse"],
                items_data=items_data,
                expected_date=serializer.validated_data.get("expected_date"),
                notes=serializer.validated_data.get("notes", ""),
                actor_user=request.user,
            )
        except InventoryError as exc:
            return Response(
                {"success": False, "error": {"detail": str(exc)}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(PurchaseOrderSerializer(po).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def submit(self, request, pk=None):
        try:
            po = submit_po_for_approval(po=self.get_object(), actor_user=request.user)
        except InventoryError as exc:
            return Response({"success": False, "error": {"detail": str(exc)}}, status=400)
        return Response(PurchaseOrderSerializer(po).data)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        try:
            po = approve_purchase_order(po=self.get_object(), actor_user=request.user)
        except InventoryError as exc:
            return Response({"success": False, "error": {"detail": str(exc)}}, status=400)
        return Response(PurchaseOrderSerializer(po).data)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        try:
            po = reject_purchase_order(
                po=self.get_object(),
                reason=request.data.get("reason", ""),
                actor_user=request.user,
            )
        except InventoryError as exc:
            return Response({"success": False, "error": {"detail": str(exc)}}, status=400)
        return Response(PurchaseOrderSerializer(po).data)


class GoodsReceiptViewSet(viewsets.ModelViewSet):
    serializer_class = GoodsReceiptSerializer
    http_method_names = ["get", "post", "head", "options"]
    queryset = (
        GoodsReceipt.objects.select_related("purchase_order", "warehouse")
        .prefetch_related("items", "items__product")
        .all()
    )

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [require_tenant_permission("purchases.view")()]
        return [require_tenant_permission("purchases.receive")()]

    def create(self, request, *args, **kwargs):
        serializer = GoodsReceiptCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            grn = post_goods_receipt(
                po=serializer.validated_data["purchase_order"],
                receipt_lines=serializer.validated_data["lines"],
                supplier_invoice_ref=serializer.validated_data.get("supplier_invoice_ref", ""),
                notes=serializer.validated_data.get("notes", ""),
                actor_user=request.user,
            )
        except InventoryError as exc:
            return Response(
                {"success": False, "error": {"detail": str(exc)}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(GoodsReceiptSerializer(grn).data, status=status.HTTP_201_CREATED)


class SupplierPaymentListCreateAPIView(generics.ListCreateAPIView):
    serializer_class = SupplierPaymentSerializer
    queryset = SupplierPayment.objects.select_related("supplier", "purchase_order").all()
    permission_classes = [require_tenant_permission("suppliers.manage")]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            pay = record_supplier_payment(
                supplier=serializer.validated_data["supplier"],
                amount=serializer.validated_data["amount"],
                purchase_order=serializer.validated_data.get("purchase_order"),
                payment_method=serializer.validated_data.get(
                    "payment_method", SupplierPayment.Method.BANK_TRANSFER
                ),
                reference=serializer.validated_data.get("reference", ""),
                notes=serializer.validated_data.get("notes", ""),
                actor_user=request.user,
            )
        except InventoryError as exc:
            return Response({"success": False, "error": {"detail": str(exc)}}, status=400)
        return Response(SupplierPaymentSerializer(pay).data, status=status.HTTP_201_CREATED)
