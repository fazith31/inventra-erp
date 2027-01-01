"""Tenant-only warehouse, employee assignment, and inter-warehouse transfer models."""
import uuid
from decimal import Decimal

from django.db import models


class Warehouse(models.Model):
    """Physical or logical storage location inside a company's tenant database."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=32, unique=True, db_index=True)
    name = models.CharField(max_length=150)
    address = models.TextField(blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=100, blank=True)
    postal_code = models.CharField(max_length=20, blank=True)
    country = models.CharField(max_length=100, default="India")
    phone = models.CharField(max_length=32, blank=True)
    email = models.EmailField(max_length=255, blank=True)

    manager = models.ForeignKey(
        "employees.Employee",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="managed_warehouses",
    )
    assigned_employees = models.ManyToManyField(
        "employees.Employee",
        through="WarehouseAssignment",
        related_name="assigned_warehouses",
        blank=True,
    )

    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "warehouses_warehouse"
        ordering = ["-is_default", "code"]

    def __str__(self) -> str:
        return f"{self.code} - {self.name}"


class WarehouseAssignment(models.Model):
    """Assigns tenant employees to specific warehouses."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    warehouse = models.ForeignKey(
        Warehouse, on_delete=models.CASCADE, related_name="employee_assignments"
    )
    employee = models.ForeignKey(
        "employees.Employee",
        on_delete=models.CASCADE,
        related_name="warehouse_assignments",
    )
    assigned_by_user_id = models.UUIDField(null=True, blank=True)
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "warehouses_assignment"
        constraints = [
            models.UniqueConstraint(
                fields=["warehouse", "employee"],
                name="uniq_warehouse_employee_assignment",
            )
        ]
        ordering = ["warehouse__code", "employee__full_name"]


class StockTransfer(models.Model):
    """Inter-warehouse stock transfer with in-transit tracking.

    Workflow:
      draft -> in_transit (deducts source on-hand, increments dest in-transit)
            -> partially_received -> received (adds dest on-hand, clears in-transit)
            -> cancelled (allowed from draft)
    """

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        IN_TRANSIT = "in_transit", "In Transit"
        PARTIALLY_RECEIVED = "partially_received", "Partially Received"
        RECEIVED = "received", "Received"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    transfer_number = models.CharField(max_length=40, unique=True, db_index=True)
    source_warehouse = models.ForeignKey(
        Warehouse, on_delete=models.PROTECT, related_name="outgoing_transfers"
    )
    destination_warehouse = models.ForeignKey(
        Warehouse, on_delete=models.PROTECT, related_name="incoming_transfers"
    )
    status = models.CharField(
        max_length=24, choices=Status.choices, default=Status.DRAFT, db_index=True
    )
    notes = models.TextField(blank=True)

    created_by_user_id = models.UUIDField(null=True, blank=True, db_index=True)
    created_by_email = models.EmailField(max_length=255, blank=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    received_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "warehouses_stock_transfer"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return (
            f"{self.transfer_number}: "
            f"{self.source_warehouse.code} -> {self.destination_warehouse.code}"
        )


class StockTransferItem(models.Model):
    """Individual line item inside an inter-warehouse stock transfer."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    transfer = models.ForeignKey(
        StockTransfer, on_delete=models.CASCADE, related_name="items"
    )
    product = models.ForeignKey(
        "inventory.Product", on_delete=models.PROTECT, related_name="transfer_items"
    )
    requested_quantity = models.DecimalField(max_digits=18, decimal_places=4)
    dispatched_quantity = models.DecimalField(
        max_digits=18, decimal_places=4, default=Decimal("0.0000")
    )
    received_quantity = models.DecimalField(
        max_digits=18, decimal_places=4, default=Decimal("0.0000")
    )
    unit_cost = models.DecimalField(
        max_digits=14, decimal_places=4, default=Decimal("0.0000")
    )
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = "warehouses_stock_transfer_item"
        constraints = [
            models.UniqueConstraint(
                fields=["transfer", "product"],
                name="uniq_transfer_product_line",
            )
        ]

    @property
    def in_transit_quantity(self) -> Decimal:
        remaining = self.dispatched_quantity - self.received_quantity
        return remaining if remaining > 0 else Decimal("0.0000")
