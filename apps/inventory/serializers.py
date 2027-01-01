from decimal import Decimal

from rest_framework import serializers

from apps.warehouses.models import Warehouse

from .models import (
    Category,
    Product,
    StockAdjustment,
    StockBalance,
    StockMovement,
    StockReconciliation,
    UnitOfMeasure,
)


class CategorySerializer(serializers.ModelSerializer):
    parent_name = serializers.CharField(source="parent.name", read_only=True, default=None)

    class Meta:
        model = Category
        fields = ("id", "name", "slug", "parent", "parent_name", "description", "is_active", "created_at")
        read_only_fields = ("id", "slug", "created_at")


class UnitOfMeasureSerializer(serializers.ModelSerializer):
    class Meta:
        model = UnitOfMeasure
        fields = ("id", "name", "abbreviation", "is_active")
        read_only_fields = ("id",)


class ProductSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True, default=None)
    unit_abbreviation = serializers.CharField(source="unit.abbreviation", read_only=True)
    total_on_hand = serializers.DecimalField(
        max_digits=18, decimal_places=4, read_only=True, default=Decimal("0.0000")
    )
    total_reserved = serializers.DecimalField(
        max_digits=18, decimal_places=4, read_only=True, default=Decimal("0.0000")
    )
    total_in_transit = serializers.DecimalField(
        max_digits=18, decimal_places=4, read_only=True, default=Decimal("0.0000")
    )
    is_low_stock = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = (
            "id",
            "name",
            "sku",
            "barcode",
            "category",
            "category_name",
            "description",
            "unit",
            "unit_abbreviation",
            "product_type",
            "purchase_price",
            "selling_price",
            "tax_percentage",
            "image",
            "min_stock_level",
            "max_stock_level",
            "is_active",
            "total_on_hand",
            "total_reserved",
            "total_in_transit",
            "is_low_stock",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")

    def get_is_low_stock(self, obj) -> bool:
        on_hand = getattr(obj, "total_on_hand", None) or Decimal("0.0000")
        return bool(obj.min_stock_level and obj.min_stock_level > 0 and on_hand <= obj.min_stock_level)


class StockBalanceSerializer(serializers.ModelSerializer):
    product_sku = serializers.CharField(source="product.sku", read_only=True)
    product_name = serializers.CharField(source="product.name", read_only=True)
    unit = serializers.CharField(source="product.unit.abbreviation", read_only=True)
    warehouse_code = serializers.CharField(source="warehouse.code", read_only=True)
    warehouse_name = serializers.CharField(source="warehouse.name", read_only=True)
    available_quantity = serializers.DecimalField(
        max_digits=18, decimal_places=4, read_only=True
    )
    inventory_value = serializers.DecimalField(
        max_digits=18, decimal_places=2, read_only=True
    )

    class Meta:
        model = StockBalance
        fields = (
            "id",
            "product",
            "product_sku",
            "product_name",
            "unit",
            "warehouse",
            "warehouse_code",
            "warehouse_name",
            "quantity_on_hand",
            "quantity_reserved",
            "available_quantity",
            "quantity_in_transit",
            "average_unit_cost",
            "inventory_value",
            "updated_at",
        )
        read_only_fields = fields


class StockMovementSerializer(serializers.ModelSerializer):
    product_sku = serializers.CharField(source="product.sku", read_only=True)
    product_name = serializers.CharField(source="product.name", read_only=True)
    warehouse_code = serializers.CharField(source="warehouse.code", read_only=True)

    class Meta:
        model = StockMovement
        fields = (
            "id",
            "movement_number",
            "product",
            "product_sku",
            "product_name",
            "warehouse",
            "warehouse_code",
            "movement_type",
            "quantity_delta",
            "reserved_delta",
            "in_transit_delta",
            "balance_after",
            "reserved_after",
            "in_transit_after",
            "unit_cost",
            "total_cost",
            "reference_type",
            "reference_id",
            "reference_number",
            "notes",
            "created_by_email",
            "created_at",
        )
        read_only_fields = fields


class OpeningStockSerializer(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.filter(is_active=True))
    warehouse = serializers.PrimaryKeyRelatedField(queryset=Warehouse.objects.filter(is_active=True))
    quantity = serializers.DecimalField(
        max_digits=18, decimal_places=4, min_value=Decimal("0.0001")
    )
    unit_cost = serializers.DecimalField(
        max_digits=14, decimal_places=4, min_value=Decimal("0.0000"), required=False
    )
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class StockAdjustmentInputSerializer(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.filter(is_active=True))
    warehouse = serializers.PrimaryKeyRelatedField(queryset=Warehouse.objects.filter(is_active=True))
    quantity_delta = serializers.DecimalField(max_digits=18, decimal_places=4)
    reason = serializers.ChoiceField(choices=StockAdjustment.Reason.choices)
    unit_cost = serializers.DecimalField(
        max_digits=14, decimal_places=4, min_value=Decimal("0.0000"), required=False
    )
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class StockAdjustmentSerializer(serializers.ModelSerializer):
    product_sku = serializers.CharField(source="product.sku", read_only=True)
    warehouse_code = serializers.CharField(source="warehouse.code", read_only=True)

    class Meta:
        model = StockAdjustment
        fields = (
            "id",
            "adjustment_number",
            "product",
            "product_sku",
            "warehouse",
            "warehouse_code",
            "quantity_delta",
            "unit_cost",
            "reason",
            "notes",
            "movement",
            "created_by_email",
            "created_at",
        )
        read_only_fields = fields


class StockReconciliationInputSerializer(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.filter(is_active=True))
    warehouse = serializers.PrimaryKeyRelatedField(queryset=Warehouse.objects.filter(is_active=True))
    counted_quantity = serializers.DecimalField(
        max_digits=18, decimal_places=4, min_value=Decimal("0.0000")
    )
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class StockReconciliationSerializer(serializers.ModelSerializer):
    product_sku = serializers.CharField(source="product.sku", read_only=True)
    warehouse_code = serializers.CharField(source="warehouse.code", read_only=True)

    class Meta:
        model = StockReconciliation
        fields = (
            "id",
            "reconciliation_number",
            "product",
            "product_sku",
            "warehouse",
            "warehouse_code",
            "system_quantity",
            "counted_quantity",
            "variance_quantity",
            "notes",
            "movement",
            "created_by_email",
            "created_at",
        )
        read_only_fields = fields
