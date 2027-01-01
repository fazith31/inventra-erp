"""Tenant-only Bill of Materials (BOM), Production Orders, Material Issues & Output records."""
import uuid
from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone


class BillOfMaterials(models.Model):
    """Versioned Bill of Materials for a finished product."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=40, unique=True, db_index=True)
    name = models.CharField(max_length=160)
    finished_product = models.ForeignKey(
        "inventory.Product",
        on_delete=models.PROTECT,
        related_name="boms",
    )
    version = models.PositiveIntegerField(default=1)
    output_quantity = models.DecimalField(
        max_digits=18,
        decimal_places=4,
        default=Decimal("1.0000"),
        validators=[MinValueValidator(Decimal("0.0001"))],
    )
    expected_wastage_pct = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("0.00")
    )
    labor_cost_per_batch = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    overhead_cost_per_batch = models.DecimalField(
        max_digits=14, decimal_places=2, default=Decimal("0.00")
    )
    is_active = models.BooleanField(default=True, db_index=True)
    notes = models.TextField(blank=True)
    created_by_user_id = models.UUIDField(null=True, blank=True)
    created_by_email = models.EmailField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "manufacturing_bom"
        constraints = [
            models.UniqueConstraint(
                fields=["finished_product", "version"],
                name="uniq_bom_product_version",
            )
        ]
        ordering = ["finished_product__name", "-version"]

    def __str__(self) -> str:
        return f"{self.code} ({self.finished_product.sku} v{self.version})"


class BillOfMaterialsItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    bom = models.ForeignKey(
        BillOfMaterials, on_delete=models.CASCADE, related_name="items"
    )
    raw_material = models.ForeignKey(
        "inventory.Product",
        on_delete=models.PROTECT,
        related_name="used_in_boms",
    )
    quantity_per_batch = models.DecimalField(
        max_digits=18,
        decimal_places=4,
        validators=[MinValueValidator(Decimal("0.0001"))],
    )
    wastage_percentage = models.DecimalField(
        max_digits=5, decimal_places=2, default=Decimal("0.00")
    )
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = "manufacturing_bom_item"
        constraints = [
            models.UniqueConstraint(
                fields=["bom", "raw_material"],
                name="uniq_bom_raw_material",
            )
        ]


class ProductionOrder(models.Model):
    """Production Order executing the full 10-step manufacturing workflow."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PLANNED = "planned", "Planned"
        IN_PROGRESS = "in_progress", "In Progress"
        PARTIALLY_COMPLETED = "partially_completed", "Partially Completed"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order_number = models.CharField(max_length=40, unique=True, db_index=True)
    finished_product = models.ForeignKey(
        "inventory.Product",
        on_delete=models.PROTECT,
        related_name="production_orders",
    )
    bom = models.ForeignKey(
        BillOfMaterials, on_delete=models.PROTECT, related_name="production_orders"
    )
    raw_material_warehouse = models.ForeignKey(
        "warehouses.Warehouse",
        on_delete=models.PROTECT,
        related_name="raw_material_productions",
    )
    finished_goods_warehouse = models.ForeignKey(
        "warehouses.Warehouse",
        on_delete=models.PROTECT,
        related_name="finished_goods_productions",
    )

    planned_quantity = models.DecimalField(
        max_digits=18,
        decimal_places=4,
        validators=[MinValueValidator(Decimal("0.0001"))],
    )
    produced_quantity = models.DecimalField(
        max_digits=18, decimal_places=4, default=Decimal("0.0000")
    )
    wastage_quantity = models.DecimalField(
        max_digits=18, decimal_places=4, default=Decimal("0.0000")
    )

    status = models.CharField(
        max_length=24, choices=Status.choices, default=Status.DRAFT, db_index=True
    )
    scheduled_date = models.DateField(default=timezone.localdate, db_index=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    # Manufacturing Cost Breakdown (Decimal only)
    material_cost = models.DecimalField(
        max_digits=16, decimal_places=2, default=Decimal("0.00")
    )
    labor_cost = models.DecimalField(
        max_digits=16, decimal_places=2, default=Decimal("0.00")
    )
    overhead_cost = models.DecimalField(
        max_digits=16, decimal_places=2, default=Decimal("0.00")
    )
    total_cost = models.DecimalField(
        max_digits=16, decimal_places=2, default=Decimal("0.00")
    )
    unit_production_cost = models.DecimalField(
        max_digits=14, decimal_places=4, default=Decimal("0.0000")
    )

    notes = models.TextField(blank=True)
    created_by_user_id = models.UUIDField(null=True, blank=True)
    created_by_email = models.EmailField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "manufacturing_production_order"
        ordering = ["-created_at"]

    @property
    def pending_quantity(self) -> Decimal:
        rem = self.planned_quantity - self.produced_quantity
        return rem if rem > 0 else Decimal("0.0000")

    @property
    def yield_percentage(self) -> Decimal:
        total = self.produced_quantity + self.wastage_quantity
        if total <= 0:
            return Decimal("0.00")
        return ((self.produced_quantity / total) * Decimal("100.00")).quantize(Decimal("0.01"))


class ProductionOrderMaterial(models.Model):
    """Material requirement snapshot & issued tracking per ProductionOrder."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    production_order = models.ForeignKey(
        ProductionOrder, on_delete=models.CASCADE, related_name="materials"
    )
    raw_material = models.ForeignKey(
        "inventory.Product",
        on_delete=models.PROTECT,
        related_name="production_material_lines",
    )
    required_quantity = models.DecimalField(max_digits=18, decimal_places=4)
    issued_quantity = models.DecimalField(
        max_digits=18, decimal_places=4, default=Decimal("0.0000")
    )
    unit_cost = models.DecimalField(
        max_digits=14, decimal_places=4, default=Decimal("0.0000")
    )
    total_cost = models.DecimalField(
        max_digits=16, decimal_places=2, default=Decimal("0.00")
    )

    class Meta:
        db_table = "manufacturing_production_material"
        constraints = [
            models.UniqueConstraint(
                fields=["production_order", "raw_material"],
                name="uniq_prod_order_material",
            )
        ]

    @property
    def pending_issue_quantity(self) -> Decimal:
        rem = self.required_quantity - self.issued_quantity
        return rem if rem > 0 else Decimal("0.0000")


class ProductionOutputRecord(models.Model):
    """Supports partial or full production output and wastage recording."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    production_order = models.ForeignKey(
        ProductionOrder, on_delete=models.CASCADE, related_name="output_records"
    )
    output_number = models.CharField(max_length=40, unique=True, db_index=True)
    good_quantity = models.DecimalField(max_digits=18, decimal_places=4)
    wastage_quantity = models.DecimalField(
        max_digits=18, decimal_places=4, default=Decimal("0.0000")
    )
    batch_cost = models.DecimalField(
        max_digits=16, decimal_places=2, default=Decimal("0.00")
    )
    unit_cost = models.DecimalField(
        max_digits=14, decimal_places=4, default=Decimal("0.0000")
    )
    notes = models.TextField(blank=True)
    recorded_by_user_id = models.UUIDField(null=True, blank=True)
    recorded_by_email = models.EmailField(max_length=255, blank=True)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "manufacturing_production_output"
        ordering = ["-recorded_at"]
