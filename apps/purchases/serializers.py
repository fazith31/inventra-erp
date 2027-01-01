from decimal import Decimal

from rest_framework import serializers

from apps.inventory.models import Product

from .models import (
    GoodsReceipt,
    GoodsReceiptItem,
    PurchaseOrder,
    PurchaseOrderItem,
    SupplierPayment,
)


class PurchaseOrderItemSerializer(serializers.ModelSerializer):
    product_sku = serializers.CharField(source="product.sku", read_only=True)
    product_name = serializers.CharField(source="product.name", read_only=True)
    pending_quantity = serializers.DecimalField(
        max_digits=18, decimal_places=4, read_only=True
    )

    class Meta:
        model = PurchaseOrderItem
        fields = (
            "id",
            "product",
            "product_sku",
            "product_name",
            "quantity",
            "received_quantity",
            "damaged_quantity",
            "pending_quantity",
            "unit_price",
            "discount_amount",
            "tax_percentage",
            "tax_amount",
            "line_total",
        )
        read_only_fields = fields


class PurchaseOrderItemInputSerializer(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.filter(is_active=True))
    quantity = serializers.DecimalField(
        max_digits=18, decimal_places=4, min_value=Decimal("0.0001")
    )
    unit_price = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.00"), required=False
    )
    discount_amount = serializers.DecimalField(
        max_digits=14, decimal_places=2, min_value=Decimal("0.00"), required=False, default=Decimal("0.00")
    )
    tax_percentage = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=Decimal("0.00"), required=False
    )


class PurchaseOrderSerializer(serializers.ModelSerializer):
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)
    warehouse_code = serializers.CharField(source="warehouse.code", read_only=True)
    items = PurchaseOrderItemSerializer(many=True, read_only=True)
    items_input = PurchaseOrderItemInputSerializer(many=True, write_only=True, required=False)

    class Meta:
        model = PurchaseOrder
        fields = (
            "id",
            "po_number",
            "supplier",
            "supplier_name",
            "warehouse",
            "warehouse_code",
            "status",
            "order_date",
            "expected_date",
            "subtotal",
            "discount_total",
            "tax_total",
            "grand_total",
            "notes",
            "rejection_reason",
            "created_by_email",
            "approved_by_email",
            "approved_at",
            "items",
            "items_input",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "po_number",
            "status",
            "subtotal",
            "discount_total",
            "tax_total",
            "grand_total",
            "rejection_reason",
            "created_by_email",
            "approved_by_email",
            "approved_at",
            "created_at",
            "updated_at",
        )


class GoodsReceiptItemSerializer(serializers.ModelSerializer):
    product_sku = serializers.CharField(source="product.sku", read_only=True)
    product_name = serializers.CharField(source="product.name", read_only=True)

    class Meta:
        model = GoodsReceiptItem
        fields = (
            "id",
            "po_item",
            "product",
            "product_sku",
            "product_name",
            "accepted_quantity",
            "damaged_quantity",
            "rejected_quantity",
            "unit_cost",
            "line_value",
            "notes",
        )
        read_only_fields = fields


class GoodsReceiptLineInputSerializer(serializers.Serializer):
    po_item_id = serializers.UUIDField()
    accepted_quantity = serializers.DecimalField(
        max_digits=18, decimal_places=4, min_value=Decimal("0.0000"), default=Decimal("0.0000")
    )
    damaged_quantity = serializers.DecimalField(
        max_digits=18, decimal_places=4, min_value=Decimal("0.0000"), default=Decimal("0.0000")
    )
    rejected_quantity = serializers.DecimalField(
        max_digits=18, decimal_places=4, min_value=Decimal("0.0000"), default=Decimal("0.0000")
    )
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class GoodsReceiptSerializer(serializers.ModelSerializer):
    po_number = serializers.CharField(source="purchase_order.po_number", read_only=True)
    warehouse_code = serializers.CharField(source="warehouse.code", read_only=True)
    items = GoodsReceiptItemSerializer(many=True, read_only=True)

    class Meta:
        model = GoodsReceipt
        fields = (
            "id",
            "grn_number",
            "purchase_order",
            "po_number",
            "warehouse",
            "warehouse_code",
            "received_date",
            "supplier_invoice_ref",
            "notes",
            "total_accepted_value",
            "received_by_email",
            "items",
            "created_at",
        )
        read_only_fields = fields


class GoodsReceiptCreateSerializer(serializers.Serializer):
    purchase_order = serializers.PrimaryKeyRelatedField(queryset=PurchaseOrder.objects.all())
    supplier_invoice_ref = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    lines = GoodsReceiptLineInputSerializer(many=True)


class SupplierPaymentSerializer(serializers.ModelSerializer):
    supplier_name = serializers.CharField(source="supplier.name", read_only=True)

    class Meta:
        model = SupplierPayment
        fields = (
            "id",
            "payment_number",
            "supplier",
            "supplier_name",
            "purchase_order",
            "amount",
            "payment_date",
            "payment_method",
            "reference",
            "notes",
            "created_by_email",
            "created_at",
        )
        read_only_fields = ("id", "payment_number", "created_by_email", "created_at")
