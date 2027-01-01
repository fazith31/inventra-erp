from decimal import Decimal

from rest_framework import serializers

from apps.employees.models import Employee
from apps.inventory.models import Product

from .models import StockTransfer, StockTransferItem, Warehouse, WarehouseAssignment


class WarehouseSerializer(serializers.ModelSerializer):
    manager_name = serializers.CharField(source="manager.full_name", read_only=True, default=None)
    assigned_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Warehouse
        fields = (
            "id",
            "code",
            "name",
            "address",
            "city",
            "state",
            "postal_code",
            "country",
            "phone",
            "email",
            "manager",
            "manager_name",
            "assigned_count",
            "is_default",
            "is_active",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "created_at", "updated_at")


class WarehouseAssignmentSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.full_name", read_only=True)
    employee_email = serializers.CharField(source="employee.email", read_only=True)
    warehouse_code = serializers.CharField(source="warehouse.code", read_only=True)

    class Meta:
        model = WarehouseAssignment
        fields = (
            "id",
            "warehouse",
            "warehouse_code",
            "employee",
            "employee_name",
            "employee_email",
            "assigned_at",
        )
        read_only_fields = ("id", "assigned_at")


class WarehouseAssignEmployeeSerializer(serializers.Serializer):
    employee_id = serializers.PrimaryKeyRelatedField(
        queryset=Employee.objects.filter(is_active=True), source="employee"
    )


class StockTransferItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)
    product_sku = serializers.CharField(source="product.sku", read_only=True)
    in_transit_quantity = serializers.DecimalField(
        max_digits=18, decimal_places=4, read_only=True
    )

    class Meta:
        model = StockTransferItem
        fields = (
            "id",
            "product",
            "product_sku",
            "product_name",
            "requested_quantity",
            "dispatched_quantity",
            "received_quantity",
            "in_transit_quantity",
            "unit_cost",
            "notes",
        )
        read_only_fields = (
            "id",
            "dispatched_quantity",
            "received_quantity",
            "in_transit_quantity",
            "unit_cost",
        )


class StockTransferItemInputSerializer(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.filter(is_active=True))
    requested_quantity = serializers.DecimalField(
        max_digits=18, decimal_places=4, min_value=Decimal("0.0001")
    )
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class StockTransferSerializer(serializers.ModelSerializer):
    source_warehouse_code = serializers.CharField(source="source_warehouse.code", read_only=True)
    destination_warehouse_code = serializers.CharField(
        source="destination_warehouse.code", read_only=True
    )
    items = StockTransferItemSerializer(many=True, read_only=True)
    items_input = StockTransferItemInputSerializer(many=True, write_only=True, required=False)

    class Meta:
        model = StockTransfer
        fields = (
            "id",
            "transfer_number",
            "source_warehouse",
            "source_warehouse_code",
            "destination_warehouse",
            "destination_warehouse_code",
            "status",
            "notes",
            "created_by_email",
            "dispatched_at",
            "received_at",
            "items",
            "items_input",
            "created_at",
            "updated_at",
        )
        read_only_fields = (
            "id",
            "transfer_number",
            "status",
            "created_by_email",
            "dispatched_at",
            "received_at",
            "created_at",
            "updated_at",
        )

    def validate(self, attrs):
        src = attrs.get("source_warehouse") or getattr(self.instance, "source_warehouse", None)
        dst = attrs.get("destination_warehouse") or getattr(
            self.instance, "destination_warehouse", None
        )
        if src and dst and src.id == dst.id:
            raise serializers.ValidationError(
                "Source and destination warehouses must be different."
            )
        return attrs


class StockTransferReceiveSerializer(serializers.Serializer):
    """Map of product UUID string -> quantity received in this delivery."""

    receipts = serializers.DictField(
        child=serializers.DecimalField(
            max_digits=18, decimal_places=4, min_value=Decimal("0.0001")
        )
    )
