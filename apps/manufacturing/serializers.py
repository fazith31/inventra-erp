from decimal import Decimal

from rest_framework import serializers

from apps.inventory.models import Product

from .models import (
    BillOfMaterials,
    BillOfMaterialsItem,
    ProductionOrder,
    ProductionOrderMaterial,
    ProductionOutputRecord,
)


class BOMItemSerializer(serializers.ModelSerializer):
    raw_material_sku = serializers.CharField(source="raw_material.sku", read_only=True)
    raw_material_name = serializers.CharField(source="raw_material.name", read_only=True)

    class Meta:
        model = BillOfMaterialsItem
        fields = (
            "id",
            "raw_material",
            "raw_material_sku",
            "raw_material_name",
            "quantity_per_batch",
            "wastage_percentage",
            "notes",
        )


class BOMItemInputSerializer(serializers.Serializer):
    raw_material = serializers.PrimaryKeyRelatedField(queryset=Product.objects.filter(is_active=True))
    quantity_per_batch = serializers.DecimalField(
        max_digits=18, decimal_places=4, min_value=Decimal("0.0001")
    )
    wastage_percentage = serializers.DecimalField(
        max_digits=5, decimal_places=2, min_value=Decimal("0.00"), required=False, default=Decimal("0.00")
    )
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class BillOfMaterialsSerializer(serializers.ModelSerializer):
    finished_product_sku = serializers.CharField(source="finished_product.sku", read_only=True)
    finished_product_name = serializers.CharField(source="finished_product.name", read_only=True)
    items = BOMItemSerializer(many=True, read_only=True)
    items_input = BOMItemInputSerializer(many=True, write_only=True, required=False)

    class Meta:
        model = BillOfMaterials
        fields = (
            "id",
            "code",
            "name",
            "finished_product",
            "finished_product_sku",
            "finished_product_name",
            "version",
            "output_quantity",
            "expected_wastage_pct",
            "labor_cost_per_batch",
            "overhead_cost_per_batch",
            "is_active",
            "notes",
            "items",
            "items_input",
            "created_at",
        )
        read_only_fields = ("id", "code", "version", "created_at")


class ProductionOrderMaterialSerializer(serializers.ModelSerializer):
    raw_material_sku = serializers.CharField(source="raw_material.sku", read_only=True)
    raw_material_name = serializers.CharField(source="raw_material.name", read_only=True)
    pending_issue_quantity = serializers.DecimalField(
        max_digits=18, decimal_places=4, read_only=True
    )

    class Meta:
        model = ProductionOrderMaterial
        fields = (
            "id",
            "raw_material",
            "raw_material_sku",
            "raw_material_name",
            "required_quantity",
            "issued_quantity",
            "pending_issue_quantity",
            "unit_cost",
            "total_cost",
        )


class ProductionOutputRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductionOutputRecord
        fields = (
            "id",
            "output_number",
            "good_quantity",
            "wastage_quantity",
            "batch_cost",
            "unit_cost",
            "notes",
            "recorded_by_email",
            "recorded_at",
        )


class ProductionOrderSerializer(serializers.ModelSerializer):
    finished_product_sku = serializers.CharField(source="finished_product.sku", read_only=True)
    finished_product_name = serializers.CharField(source="finished_product.name", read_only=True)
    bom_code = serializers.CharField(source="bom.code", read_only=True)
    pending_quantity = serializers.DecimalField(max_digits=18, decimal_places=4, read_only=True)
    yield_percentage = serializers.DecimalField(max_digits=6, decimal_places=2, read_only=True)
    materials = ProductionOrderMaterialSerializer(many=True, read_only=True)
    output_records = ProductionOutputRecordSerializer(many=True, read_only=True)

    class Meta:
        model = ProductionOrder
        fields = (
            "id",
            "order_number",
            "finished_product",
            "finished_product_sku",
            "finished_product_name",
            "bom",
            "bom_code",
            "raw_material_warehouse",
            "finished_goods_warehouse",
            "planned_quantity",
            "produced_quantity",
            "pending_quantity",
            "wastage_quantity",
            "yield_percentage",
            "status",
            "scheduled_date",
            "material_cost",
            "labor_cost",
            "overhead_cost",
            "total_cost",
            "unit_production_cost",
            "notes",
            "materials",
            "output_records",
            "created_at",
        )
        read_only_fields = (
            "id",
            "order_number",
            "finished_product",
            "produced_quantity",
            "wastage_quantity",
            "status",
            "material_cost",
            "labor_cost",
            "overhead_cost",
            "total_cost",
            "unit_production_cost",
            "created_at",
        )


class ProductionOutputInputSerializer(serializers.Serializer):
    good_quantity = serializers.DecimalField(
        max_digits=18, decimal_places=4, min_value=Decimal("0.0000")
    )
    wastage_quantity = serializers.DecimalField(
        max_digits=18, decimal_places=4, min_value=Decimal("0.0000"), default=Decimal("0.0000")
    )
    notes = serializers.CharField(required=False, allow_blank=True, default="")
