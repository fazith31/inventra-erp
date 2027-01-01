from decimal import Decimal

from rest_framework import serializers

from apps.inventory.models import Product

from .models import (
    Invoice,
    InvoiceItem,
    InvoicePayment,
    SalesOrder,
    SalesOrderItem,
    SalesReturn,
    SalesReturnItem,
    Shipment,
    ShipmentItem,
)


class SalesOrderItemSerializer(serializers.ModelSerializer):
    product_sku = serializers.CharField(source="product.sku", read_only=True)
    product_name = serializers.CharField(source="product.name", read_only=True)
    pending_dispatch_quantity = serializers.DecimalField(
        max_digits=18, decimal_places=4, read_only=True
    )

    class Meta:
        model = SalesOrderItem
        fields = (
            "id",
            "product",
            "product_sku",
            "product_name",
            "quantity",
            "reserved_quantity",
            "dispatched_quantity",
            "returned_quantity",
            "pending_dispatch_quantity",
            "unit_price",
            "discount_amount",
            "tax_percentage",
            "tax_amount",
            "line_total",
        )
        read_only_fields = fields


class SalesOrderItemInputSerializer(serializers.Serializer):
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


class SalesOrderSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source="customer.name", read_only=True)
    warehouse_code = serializers.CharField(source="warehouse.code", read_only=True)
    items = SalesOrderItemSerializer(many=True, read_only=True)
    items_input = SalesOrderItemInputSerializer(many=True, write_only=True, required=False)

    class Meta:
        model = SalesOrder
        fields = (
            "id",
            "so_number",
            "customer",
            "customer_name",
            "warehouse",
            "warehouse_code",
            "status",
            "order_date",
            "expected_dispatch_date",
            "subtotal",
            "discount_total",
            "tax_total",
            "grand_total",
            "notes",
            "created_by_email",
            "confirmed_at",
            "cancelled_at",
            "items",
            "items_input",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "so_number",
            "status",
            "subtotal",
            "discount_total",
            "tax_total",
            "grand_total",
            "created_by_email",
            "confirmed_at",
            "cancelled_at",
            "created_at",
            "updated_at",
        )


class ShipmentItemSerializer(serializers.ModelSerializer):
    product_sku = serializers.CharField(source="product.sku", read_only=True)

    class Meta:
        model = ShipmentItem
        fields = ("id", "so_item", "product", "product_sku", "quantity")


class ShipmentSerializer(serializers.ModelSerializer):
    so_number = serializers.CharField(source="sales_order.so_number", read_only=True)
    items = ShipmentItemSerializer(many=True, read_only=True)

    class Meta:
        model = Shipment
        fields = (
            "id",
            "shipment_number",
            "sales_order",
            "so_number",
            "warehouse",
            "dispatch_date",
            "carrier",
            "tracking_number",
            "notes",
            "dispatched_by_email",
            "items",
            "created_at",
        )


class ShipmentLineInputSerializer(serializers.Serializer):
    so_item_id = serializers.UUIDField()
    quantity = serializers.DecimalField(
        max_digits=18, decimal_places=4, min_value=Decimal("0.0001")
    )


class ShipmentCreateSerializer(serializers.Serializer):
    sales_order = serializers.PrimaryKeyRelatedField(queryset=SalesOrder.objects.all())
    carrier = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    tracking_number = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    lines = ShipmentLineInputSerializer(many=True)


class SalesReturnItemSerializer(serializers.ModelSerializer):
    product_sku = serializers.CharField(source="product.sku", read_only=True)

    class Meta:
        model = SalesReturnItem
        fields = ("id", "so_item", "product", "product_sku", "quantity", "restock", "credit_amount", "notes")


class SalesReturnSerializer(serializers.ModelSerializer):
    so_number = serializers.CharField(source="sales_order.so_number", read_only=True)
    items = SalesReturnItemSerializer(many=True, read_only=True)

    class Meta:
        model = SalesReturn
        fields = (
            "id",
            "return_number",
            "sales_order",
            "so_number",
            "warehouse",
            "return_date",
            "reason",
            "total_credit_amount",
            "processed_by_email",
            "items",
            "created_at",
        )


class SalesReturnLineInputSerializer(serializers.Serializer):
    so_item_id = serializers.UUIDField()
    quantity = serializers.DecimalField(
        max_digits=18, decimal_places=4, min_value=Decimal("0.0001")
    )
    restock = serializers.BooleanField(default=True)
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class SalesReturnCreateSerializer(serializers.Serializer):
    sales_order = serializers.PrimaryKeyRelatedField(queryset=SalesOrder.objects.all())
    reason = serializers.CharField(required=False, allow_blank=True, default="")
    lines = SalesReturnLineInputSerializer(many=True)


class InvoiceItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = InvoiceItem
        fields = (
            "id",
            "product_sku",
            "product_name",
            "quantity",
            "unit_price",
            "discount_amount",
            "tax_percentage",
            "tax_amount",
            "line_total",
        )


class InvoiceSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source="customer.name", read_only=True)
    balance_due = serializers.DecimalField(max_digits=16, decimal_places=2, read_only=True)
    items = InvoiceItemSerializer(many=True, read_only=True)

    class Meta:
        model = Invoice
        fields = (
            "id",
            "invoice_number",
            "sales_order",
            "customer",
            "customer_name",
            "invoice_date",
            "due_date",
            "company_snapshot",
            "customer_snapshot",
            "currency",
            "subtotal",
            "discount_total",
            "tax_total",
            "grand_total",
            "amount_paid",
            "balance_due",
            "payment_status",
            "notes",
            "items",
            "created_at",
        )


class InvoicePaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = InvoicePayment
        fields = (
            "id",
            "payment_number",
            "invoice",
            "amount",
            "payment_date",
            "payment_method",
            "reference",
            "notes",
            "created_by_email",
            "created_at",
        )
        read_only_fields = ("id", "payment_number", "created_by_email", "created_at")
