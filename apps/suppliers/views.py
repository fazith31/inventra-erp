from decimal import Decimal

from django.db.models import Count, Sum
from rest_framework import filters, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.inventory.services import next_doc_number
from apps.purchases.models import GoodsReceiptItem, PurchaseOrder
from apps.purchases.serializers import PurchaseOrderSerializer
from apps.tenants.permissions import require_tenant_permission

from .models import Supplier
from .serializers import SupplierSerializer


class SupplierViewSet(viewsets.ModelViewSet):
    serializer_class = SupplierSerializer
    queryset = Supplier.objects.all()
    permission_classes = [require_tenant_permission("suppliers.manage")]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["code", "name", "contact_person", "email", "phone", "tax_id"]
    ordering_fields = ["name", "code", "outstanding_balance", "created_at"]

    def perform_create(self, serializer):
        code = serializer.validated_data.get("code") or next_doc_number("SUP", width=4)
        serializer.save(code=code)

    @action(detail=True, methods=["get"], url_path="purchase-history")
    def purchase_history(self, request, pk=None):
        supplier = self.get_object()
        orders = PurchaseOrder.objects.filter(supplier=supplier).select_related("warehouse")
        return Response(PurchaseOrderSerializer(orders, many=True).data)

    @action(detail=True, methods=["get"])
    def performance(self, request, pk=None):
        supplier = self.get_object()
        orders_agg = PurchaseOrder.objects.filter(supplier=supplier).aggregate(
            total_orders=Count("id"),
            total_spend=Sum("grand_total"),
        )
        receipts_agg = GoodsReceiptItem.objects.filter(
            goods_receipt__purchase_order__supplier=supplier
        ).aggregate(
            accepted_qty=Sum("accepted_quantity"),
            damaged_qty=Sum("damaged_quantity"),
            rejected_qty=Sum("rejected_quantity"),
        )
        accepted = receipts_agg["accepted_qty"] or Decimal("0.0000")
        damaged = receipts_agg["damaged_qty"] or Decimal("0.0000")
        rejected = receipts_agg["rejected_qty"] or Decimal("0.0000")
        total_inspected = accepted + damaged + rejected
        acceptance_rate = (
            ((accepted / total_inspected) * Decimal("100.00")).quantize(Decimal("0.01"))
            if total_inspected > 0
            else Decimal("0.00")
        )
        return Response(
            {
                "supplier_id": str(supplier.id),
                "supplier_name": supplier.name,
                "total_orders": orders_agg["total_orders"] or 0,
                "total_spend": (orders_agg["total_spend"] or Decimal("0.00")).quantize(Decimal("0.01")),
                "outstanding_balance": supplier.outstanding_balance,
                "accepted_quantity": accepted,
                "damaged_quantity": damaged,
                "rejected_quantity": rejected,
                "acceptance_rate_pct": acceptance_rate,
            }
        )
