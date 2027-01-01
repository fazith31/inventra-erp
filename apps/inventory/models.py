"""Tenant-only catalog, inventory balance, append-only ledger, adjustment, and reconciliation models."""
import uuid
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils.text import slugify


def validate_product_image(image_file):
    """Validate uploaded product image size (<= 5 MB) and safe file extension."""
    max_bytes = 5 * 1024 * 1024
    if image_file.size > max_bytes:
        raise ValidationError("Product image must be 5 MB or smaller.")
    allowed_exts = (".jpg", ".jpeg", ".png", ".webp")
    name_lower = (image_file.name or "").lower()
    if not any(name_lower.endswith(ext) for ext in allowed_exts):
        raise ValidationError("Allowed image formats: JPG, JPEG, PNG, WEBP.")


class Category(models.Model):
    """Hierarchical product category inside a tenant database."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=140, unique=True, db_index=True)
    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="subcategories",
    )
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "inventory_category"
        ordering = ["name"]
        verbose_name_plural = "Categories"

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name)[:120] or "category"
            candidate = base
            idx = 1
            while Category.objects.filter(slug=candidate).exclude(pk=self.pk).exists():
                candidate = f"{base}-{idx}"
                idx += 1
            self.slug = candidate
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class UnitOfMeasure(models.Model):
    """Unit of measurement (e.g. Piece/pcs, Kilogram/kg, Liter/ltr)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=64, unique=True)
    abbreviation = models.CharField(max_length=16, unique=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "inventory_unit_of_measure"
        ordering = ["name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.abbreviation})"


class Product(models.Model):
    """Tenant-scoped product catalog entry (trading goods, raw materials, finished goods)."""

    class ProductType(models.TextChoices):
        TRADING_GOOD = "trading_good", "Trading Good"
        RAW_MATERIAL = "raw_material", "Raw Material"
        FINISHED_GOOD = "finished_good", "Finished Good"
        CONSUMABLE = "consumable", "Consumable"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200, db_index=True)
    sku = models.CharField(max_length=64, unique=True, db_index=True)
    barcode = models.CharField(
        max_length=64, null=True, blank=True, unique=True, db_index=True
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="products",
    )
    description = models.TextField(blank=True)
    unit = models.ForeignKey(
        UnitOfMeasure, on_delete=models.PROTECT, related_name="products"
    )
    product_type = models.CharField(
        max_length=24,
        choices=ProductType.choices,
        default=ProductType.TRADING_GOOD,
        db_index=True,
    )

    purchase_price = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    selling_price = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    tax_percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )

    image = models.ImageField(
        upload_to="products/",
        null=True,
        blank=True,
        validators=[validate_product_image],
    )
    min_stock_level = models.DecimalField(
        max_digits=18,
        decimal_places=4,
        default=Decimal("0.0000"),
        validators=[MinValueValidator(Decimal("0.0000"))],
    )
    max_stock_level = models.DecimalField(
        max_digits=18,
        decimal_places=4,
        default=Decimal("0.0000"),
        validators=[MinValueValidator(Decimal("0.0000"))],
    )

    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "inventory_product"
        ordering = ["name"]
        indexes = [
            models.Index(fields=["category", "is_active"]),
            models.Index(fields=["product_type", "is_active"]),
        ]

    def clean(self):
        if self.barcode == "":
            self.barcode = None
        if (
            self.max_stock_level
            and self.max_stock_level > 0
            and self.min_stock_level > self.max_stock_level
        ):
            raise ValidationError(
                {"max_stock_level": "Maximum stock level must be >= minimum stock level."}
            )

    def save(self, *args, **kwargs):
        if self.barcode == "":
            self.barcode = None
        self.sku = self.sku.strip().upper()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.sku} - {self.name}"


class StockBalance(models.Model):
    """Current materialised stock balance per (product, warehouse).

    Always mutated exclusively through `apps.inventory.services` inside an atomic
    transaction with `select_for_update()` locking and an accompanying immutable
    `StockMovement` ledger row.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="stock_balances"
    )
    warehouse = models.ForeignKey(
        "warehouses.Warehouse",
        on_delete=models.PROTECT,
        related_name="stock_balances",
    )
    quantity_on_hand = models.DecimalField(
        max_digits=18, decimal_places=4, default=Decimal("0.0000")
    )
    quantity_reserved = models.DecimalField(
        max_digits=18, decimal_places=4, default=Decimal("0.0000")
    )
    quantity_in_transit = models.DecimalField(
        max_digits=18, decimal_places=4, default=Decimal("0.0000")
    )
    average_unit_cost = models.DecimalField(
        max_digits=14, decimal_places=4, default=Decimal("0.0000")
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "inventory_stock_balance"
        constraints = [
            models.UniqueConstraint(
                fields=["product", "warehouse"],
                name="uniq_stock_product_warehouse",
            )
        ]
        indexes = [
            models.Index(fields=["warehouse", "product"]),
        ]

    @property
    def available_quantity(self) -> Decimal:
        return self.quantity_on_hand - self.quantity_reserved

    @property
    def inventory_value(self) -> Decimal:
        return (self.quantity_on_hand * self.average_unit_cost).quantize(Decimal("0.01"))

    def __str__(self) -> str:
        return f"{self.product.sku} @ {self.warehouse.code}: {self.quantity_on_hand}"


class StockMovement(models.Model):
    """STRICTLY APPEND-ONLY stock ledger recording every stock mutation."""

    class MovementType(models.TextChoices):
        OPENING_STOCK = "opening_stock", "Opening Stock"
        PURCHASE_RECEIPT = "purchase_receipt", "Purchase Receipt"
        SALES_DISPATCH = "sales_dispatch", "Sales Dispatch"
        ADJUSTMENT_IN = "adjustment_in", "Adjustment In"
        ADJUSTMENT_OUT = "adjustment_out", "Adjustment Out"
        TRANSFER_OUT = "transfer_out", "Transfer Out"
        TRANSFER_IN = "transfer_in", "Transfer In"
        RESERVATION = "reservation", "Stock Reservation"
        RELEASE = "release", "Reservation Release"
        RECONCILIATION = "reconciliation", "Reconciliation"
        MANUFACTURING_ISSUE = "manufacturing_issue", "Manufacturing Issue"
        MANUFACTURING_OUTPUT = "manufacturing_output", "Manufacturing Output"
        WASTAGE = "wastage", "Wastage"
        SALES_RETURN = "sales_return", "Sales Return"
        PURCHASE_RETURN = "purchase_return", "Purchase Return"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    movement_number = models.CharField(max_length=40, unique=True, db_index=True)
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="stock_movements"
    )
    warehouse = models.ForeignKey(
        "warehouses.Warehouse",
        on_delete=models.PROTECT,
        related_name="stock_movements",
    )
    movement_type = models.CharField(
        max_length=32, choices=MovementType.choices, db_index=True
    )

    quantity_delta = models.DecimalField(
        max_digits=18, decimal_places=4, default=Decimal("0.0000")
    )
    reserved_delta = models.DecimalField(
        max_digits=18, decimal_places=4, default=Decimal("0.0000")
    )
    in_transit_delta = models.DecimalField(
        max_digits=18, decimal_places=4, default=Decimal("0.0000")
    )

    balance_after = models.DecimalField(max_digits=18, decimal_places=4)
    reserved_after = models.DecimalField(max_digits=18, decimal_places=4)
    in_transit_after = models.DecimalField(
        max_digits=18, decimal_places=4, default=Decimal("0.0000")
    )

    unit_cost = models.DecimalField(
        max_digits=14, decimal_places=4, default=Decimal("0.0000")
    )
    total_cost = models.DecimalField(
        max_digits=16, decimal_places=2, default=Decimal("0.00")
    )

    reference_type = models.CharField(max_length=64, blank=True, db_index=True)
    reference_id = models.CharField(max_length=64, blank=True, db_index=True)
    reference_number = models.CharField(max_length=64, blank=True)
    notes = models.TextField(blank=True)

    # Zero cross-DB FK: stores central user UUID only
    created_by_user_id = models.UUIDField(null=True, blank=True, db_index=True)
    created_by_email = models.EmailField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "inventory_stock_movement"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["product", "warehouse", "-created_at"]),
            models.Index(fields=["movement_type", "-created_at"]),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError(
                "StockMovement ledger entries are append-only and cannot be modified."
            )
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "StockMovement ledger entries are append-only and cannot be deleted."
        )

    def __str__(self) -> str:
        return f"{self.movement_number} {self.movement_type} {self.product.sku} ({self.quantity_delta})"


class StockAdjustment(models.Model):
    """Audited manual stock adjustment record."""

    class Reason(models.TextChoices):
        OPENING = "opening", "Opening Stock"
        DAMAGED = "damaged", "Damaged / Broken"
        EXPIRED = "expired", "Expired"
        FOUND = "found", "Found Stock"
        LOST = "lost", "Shrinkage / Lost"
        CORRECTION = "correction", "Data Correction"
        OTHER = "other", "Other"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    adjustment_number = models.CharField(max_length=40, unique=True, db_index=True)
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="stock_adjustments"
    )
    warehouse = models.ForeignKey(
        "warehouses.Warehouse",
        on_delete=models.PROTECT,
        related_name="stock_adjustments",
    )
    quantity_delta = models.DecimalField(max_digits=18, decimal_places=4)
    unit_cost = models.DecimalField(
        max_digits=14, decimal_places=4, default=Decimal("0.0000")
    )
    reason = models.CharField(max_length=24, choices=Reason.choices)
    notes = models.TextField(blank=True)
    movement = models.OneToOneField(
        StockMovement, on_delete=models.PROTECT, related_name="stock_adjustment"
    )
    created_by_user_id = models.UUIDField(null=True, blank=True)
    created_by_email = models.EmailField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "inventory_stock_adjustment"
        ordering = ["-created_at"]


class StockReconciliation(models.Model):
    """Physical stock count reconciliation record capturing variance atomically."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reconciliation_number = models.CharField(max_length=40, unique=True, db_index=True)
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="stock_reconciliations"
    )
    warehouse = models.ForeignKey(
        "warehouses.Warehouse",
        on_delete=models.PROTECT,
        related_name="stock_reconciliations",
    )
    system_quantity = models.DecimalField(max_digits=18, decimal_places=4)
    counted_quantity = models.DecimalField(max_digits=18, decimal_places=4)
    variance_quantity = models.DecimalField(max_digits=18, decimal_places=4)
    notes = models.TextField(blank=True)
    movement = models.OneToOneField(
        StockMovement,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="stock_reconciliation",
    )
    created_by_user_id = models.UUIDField(null=True, blank=True)
    created_by_email = models.EmailField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "inventory_stock_reconciliation"
        ordering = ["-created_at"]


class TenantDocumentSequence(models.Model):
    """Atomic per-tenant counter for ledger/transfer/adjustment/order numbers."""

    prefix = models.CharField(max_length=24, primary_key=True)
    last_value = models.PositiveBigIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "inventory_document_sequence"
