"""Atomic, row-locked inventory service layer (Single Source of Truth).

Every stock balance mutation in InventoryPro ERP MUST go through this module:
- Runs inside `transaction.atomic()` using `select_for_update()`.
- Acquires locks in canonical order when updating multiple (product, warehouse) pairs
  to avoid database deadlocks.
- Enforces `CompanySettings.allow_negative_stock` (defaults to False).
- Updates weighted average unit cost on inbound movements (Decimal arithmetic only).
- Appends an immutable `StockMovement` ledger record inside the exact same transaction.
"""
from decimal import Decimal, ROUND_HALF_UP

from django.db.models import DecimalField, ExpressionWrapper, F, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.employees.models import CompanySettings, TenantAuditLog
from apps.tenants.context import tenant_atomic
from apps.warehouses.models import StockTransfer, StockTransferItem

from .models import (
    Product,
    StockAdjustment,
    StockBalance,
    StockMovement,
    StockReconciliation,
    TenantDocumentSequence,
)

ZERO = Decimal("0.0000")
TWO_PLACES = Decimal("0.01")
FOUR_PLACES = Decimal("0.0001")


class InventoryError(Exception):
    """Domain error raised for invalid inventory or transfer operations."""


class InsufficientStockError(InventoryError):
    """Raised when an operation would violate available/on-hand stock rules."""


def next_doc_number(prefix: str, *, width: int = 6) -> str:
    """Atomically generate a sequential tenant-scoped document number (e.g. MOV-000001)."""
    with tenant_atomic():
        seq, _ = TenantDocumentSequence.objects.select_for_update().get_or_create(
            prefix=prefix, defaults={"last_value": 0}
        )
        seq.last_value += 1
        seq.save(update_fields=["last_value", "updated_at"])
        return f"{prefix}-{seq.last_value:0{width}d}"


def _allow_negative_stock() -> bool:
    settings_obj = CompanySettings.objects.first()
    return bool(settings_obj and settings_obj.allow_negative_stock)


def _to_qty(value) -> Decimal:
    return Decimal(str(value)).quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)


def _to_cost(value) -> Decimal:
    return Decimal(str(value)).quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)


def _lock_balance(product, warehouse) -> StockBalance:
    """Get or create and row-lock a StockBalance inside an active transaction."""
    balance, _ = StockBalance.objects.select_for_update().get_or_create(
        product=product,
        warehouse=warehouse,
        defaults={
            "quantity_on_hand": ZERO,
            "quantity_reserved": ZERO,
            "quantity_in_transit": ZERO,
            "average_unit_cost": _to_cost(product.purchase_price),
        },
    )
    return balance


def _apply_movement(
    *,
    product,
    warehouse,
    movement_type: str,
    quantity_delta: Decimal = ZERO,
    reserved_delta: Decimal = ZERO,
    in_transit_delta: Decimal = ZERO,
    unit_cost: Decimal | None = None,
    recalculate_avg_cost: bool = False,
    reference_type: str = "",
    reference_id: str = "",
    reference_number: str = "",
    notes: str = "",
    actor_user=None,
    enforce_stock_policy: bool = True,
    balance_override: StockBalance | None = None,
) -> tuple[StockBalance, StockMovement]:
    """Core locked mutation primitive — assumes caller holds `transaction.atomic()`."""
    qty_delta = _to_qty(quantity_delta)
    res_delta = _to_qty(reserved_delta)
    trn_delta = _to_qty(in_transit_delta)

    balance = balance_override or _lock_balance(product, warehouse)

    new_on_hand = balance.quantity_on_hand + qty_delta
    new_reserved = balance.quantity_reserved + res_delta
    new_in_transit = balance.quantity_in_transit + trn_delta

    if new_reserved < ZERO:
        raise InventoryError(
            f"Cannot release more stock than reserved for {product.sku} at {warehouse.code}."
        )
    if new_in_transit < ZERO:
        new_in_transit = ZERO

    if enforce_stock_policy:
        allow_neg = _allow_negative_stock()
        if new_on_hand < ZERO and not allow_neg:
            raise InsufficientStockError(
                f"Insufficient stock for {product.sku} at {warehouse.code}: "
                f"on-hand {balance.quantity_on_hand}, requested delta {qty_delta}."
            )
        if res_delta > ZERO and (balance.quantity_on_hand - new_reserved) < ZERO and not allow_neg:
            raise InsufficientStockError(
                f"Insufficient available stock to reserve {res_delta} of "
                f"{product.sku} at {warehouse.code} (available: {balance.available_quantity})."
            )

    effective_unit_cost = (
        _to_cost(unit_cost)
        if unit_cost is not None
        else (balance.average_unit_cost or _to_cost(product.purchase_price))
    )

    if recalculate_avg_cost and qty_delta > ZERO:
        existing_qty = max(balance.quantity_on_hand, ZERO)
        existing_value = existing_qty * balance.average_unit_cost
        incoming_value = qty_delta * effective_unit_cost
        total_qty = existing_qty + qty_delta
        if total_qty > ZERO:
            balance.average_unit_cost = (
                (existing_value + incoming_value) / total_qty
            ).quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)

    balance.quantity_on_hand = new_on_hand
    balance.quantity_reserved = new_reserved
    balance.quantity_in_transit = new_in_transit
    balance.save(
        update_fields=[
            "quantity_on_hand",
            "quantity_reserved",
            "quantity_in_transit",
            "average_unit_cost",
            "updated_at",
        ]
    )

    qty_for_cost = abs(qty_delta) if qty_delta != ZERO else abs(res_delta)
    total_cost = (qty_for_cost * effective_unit_cost).quantize(
        TWO_PLACES, rounding=ROUND_HALF_UP
    )

    movement = StockMovement.objects.create(
        movement_number=next_doc_number("MOV"),
        product=product,
        warehouse=warehouse,
        movement_type=movement_type,
        quantity_delta=qty_delta,
        reserved_delta=res_delta,
        in_transit_delta=trn_delta,
        balance_after=new_on_hand,
        reserved_after=new_reserved,
        in_transit_after=new_in_transit,
        unit_cost=effective_unit_cost,
        total_cost=total_cost,
        reference_type=reference_type,
        reference_id=str(reference_id) if reference_id else "",
        reference_number=reference_number,
        notes=notes,
        created_by_user_id=getattr(actor_user, "id", None),
        created_by_email=getattr(actor_user, "email", "") or "",
    )
    return balance, movement


def record_opening_stock(
    *, product, warehouse, quantity, unit_cost=None, notes: str = "", actor_user=None
) -> tuple[StockBalance, StockMovement]:
    qty = _to_qty(quantity)
    if qty <= ZERO:
        raise InventoryError("Opening stock quantity must be greater than zero.")
    with tenant_atomic():
        return _apply_movement(
            product=product,
            warehouse=warehouse,
            movement_type=StockMovement.MovementType.OPENING_STOCK,
            quantity_delta=qty,
            unit_cost=unit_cost if unit_cost is not None else product.purchase_price,
            recalculate_avg_cost=True,
            reference_type="OpeningStock",
            notes=notes or "Opening stock entry",
            actor_user=actor_user,
        )


def receive_stock(
    *,
    product,
    warehouse,
    quantity,
    unit_cost=None,
    movement_type: str = StockMovement.MovementType.PURCHASE_RECEIPT,
    reference_type: str = "",
    reference_id: str = "",
    reference_number: str = "",
    notes: str = "",
    actor_user=None,
) -> tuple[StockBalance, StockMovement]:
    qty = _to_qty(quantity)
    if qty <= ZERO:
        raise InventoryError("Received quantity must be greater than zero.")
    with tenant_atomic():
        return _apply_movement(
            product=product,
            warehouse=warehouse,
            movement_type=movement_type,
            quantity_delta=qty,
            unit_cost=unit_cost if unit_cost is not None else product.purchase_price,
            recalculate_avg_cost=True,
            reference_type=reference_type,
            reference_id=reference_id,
            reference_number=reference_number,
            notes=notes,
            actor_user=actor_user,
        )


def dispatch_stock(
    *,
    product,
    warehouse,
    quantity,
    release_reserved: bool = False,
    movement_type: str = StockMovement.MovementType.SALES_DISPATCH,
    reference_type: str = "",
    reference_id: str = "",
    reference_number: str = "",
    notes: str = "",
    actor_user=None,
) -> tuple[StockBalance, StockMovement]:
    qty = _to_qty(quantity)
    if qty <= ZERO:
        raise InventoryError("Dispatch quantity must be greater than zero.")
    with tenant_atomic():
        return _apply_movement(
            product=product,
            warehouse=warehouse,
            movement_type=movement_type,
            quantity_delta=-qty,
            reserved_delta=-qty if release_reserved else ZERO,
            reference_type=reference_type,
            reference_id=reference_id,
            reference_number=reference_number,
            notes=notes,
            actor_user=actor_user,
        )


def reserve_stock(
    *,
    product,
    warehouse,
    quantity,
    reference_type: str = "",
    reference_id: str = "",
    reference_number: str = "",
    notes: str = "",
    actor_user=None,
) -> tuple[StockBalance, StockMovement]:
    qty = _to_qty(quantity)
    if qty <= ZERO:
        raise InventoryError("Reservation quantity must be greater than zero.")
    with tenant_atomic():
        return _apply_movement(
            product=product,
            warehouse=warehouse,
            movement_type=StockMovement.MovementType.RESERVATION,
            reserved_delta=qty,
            reference_type=reference_type,
            reference_id=reference_id,
            reference_number=reference_number,
            notes=notes,
            actor_user=actor_user,
        )


def release_stock(
    *,
    product,
    warehouse,
    quantity,
    reference_type: str = "",
    reference_id: str = "",
    reference_number: str = "",
    notes: str = "",
    actor_user=None,
) -> tuple[StockBalance, StockMovement]:
    qty = _to_qty(quantity)
    if qty <= ZERO:
        raise InventoryError("Release quantity must be greater than zero.")
    with tenant_atomic():
        return _apply_movement(
            product=product,
            warehouse=warehouse,
            movement_type=StockMovement.MovementType.RELEASE,
            reserved_delta=-qty,
            reference_type=reference_type,
            reference_id=reference_id,
            reference_number=reference_number,
            notes=notes,
            actor_user=actor_user,
        )


def adjust_stock(
    *,
    product,
    warehouse,
    quantity_delta,
    reason: str,
    unit_cost=None,
    notes: str = "",
    actor_user=None,
) -> StockAdjustment:
    delta = _to_qty(quantity_delta)
    if delta == ZERO:
        raise InventoryError("Adjustment quantity delta cannot be zero.")

    movement_type = (
        StockMovement.MovementType.OPENING_STOCK
        if reason == StockAdjustment.Reason.OPENING and delta > ZERO
        else (
            StockMovement.MovementType.ADJUSTMENT_IN
            if delta > ZERO
            else StockMovement.MovementType.ADJUSTMENT_OUT
        )
    )
    adj_number = next_doc_number("ADJ")

    with tenant_atomic():
        _balance, movement = _apply_movement(
            product=product,
            warehouse=warehouse,
            movement_type=movement_type,
            quantity_delta=delta,
            unit_cost=unit_cost,
            recalculate_avg_cost=(delta > ZERO),
            reference_type="StockAdjustment",
            reference_number=adj_number,
            notes=notes or f"Adjustment ({reason})",
            actor_user=actor_user,
        )
        adjustment = StockAdjustment.objects.create(
            adjustment_number=adj_number,
            product=product,
            warehouse=warehouse,
            quantity_delta=delta,
            unit_cost=movement.unit_cost,
            reason=reason,
            notes=notes,
            movement=movement,
            created_by_user_id=getattr(actor_user, "id", None),
            created_by_email=getattr(actor_user, "email", "") or "",
        )
        TenantAuditLog.objects.create(
            actor_user_id=getattr(actor_user, "id", None),
            actor_email=getattr(actor_user, "email", "") or "",
            action="inventory.adjusted",
            resource_type="StockAdjustment",
            resource_id=str(adjustment.id),
            metadata={
                "sku": product.sku,
                "warehouse": warehouse.code,
                "delta": str(delta),
                "reason": reason,
            },
        )
        return adjustment


def reconcile_stock(
    *, product, warehouse, counted_quantity, notes: str = "", actor_user=None
) -> StockReconciliation:
    counted = _to_qty(counted_quantity)
    if counted < ZERO:
        raise InventoryError("Physical counted quantity cannot be negative.")
    rec_number = next_doc_number("REC")

    with tenant_atomic():
        balance = _lock_balance(product, warehouse)
        system_qty = balance.quantity_on_hand
        variance = counted - system_qty
        movement = None

        if variance != ZERO:
            _balance, movement = _apply_movement(
                product=product,
                warehouse=warehouse,
                movement_type=StockMovement.MovementType.RECONCILIATION,
                quantity_delta=variance,
                reference_type="StockReconciliation",
                reference_number=rec_number,
                notes=notes or f"Reconciled {system_qty} -> {counted}",
                actor_user=actor_user,
                balance_override=balance,
            )

        reconciliation = StockReconciliation.objects.create(
            reconciliation_number=rec_number,
            product=product,
            warehouse=warehouse,
            system_quantity=system_qty,
            counted_quantity=counted,
            variance_quantity=variance,
            notes=notes,
            movement=movement,
            created_by_user_id=getattr(actor_user, "id", None),
            created_by_email=getattr(actor_user, "email", "") or "",
        )
        TenantAuditLog.objects.create(
            actor_user_id=getattr(actor_user, "id", None),
            actor_email=getattr(actor_user, "email", "") or "",
            action="inventory.reconciled",
            resource_type="StockReconciliation",
            resource_id=str(reconciliation.id),
            metadata={
                "sku": product.sku,
                "warehouse": warehouse.code,
                "system_qty": str(system_qty),
                "counted_qty": str(counted),
                "variance": str(variance),
            },
        )
        return reconciliation


def dispatch_warehouse_transfer(
    *, transfer: StockTransfer, actor_user=None
) -> StockTransfer:
    """Move stock out of source warehouse into destination's in-transit tracking."""
    with tenant_atomic():
        locked_transfer = (
            StockTransfer.objects.select_for_update()
            .select_related("source_warehouse", "destination_warehouse")
            .get(pk=transfer.pk)
        )
        if locked_transfer.status != StockTransfer.Status.DRAFT:
            raise InventoryError("Only draft transfers can be dispatched.")

        items = list(
            StockTransferItem.objects.select_related("product")
            .filter(transfer=locked_transfer)
            .order_by("product_id")
        )
        if not items:
            raise InventoryError("Cannot dispatch a transfer with no line items.")

        src = locked_transfer.source_warehouse
        dst = locked_transfer.destination_warehouse

        for item in items:
            qty = _to_qty(item.requested_quantity)
            if qty <= ZERO:
                raise InventoryError(f"Invalid quantity for {item.product.sku}.")

            # Lock both balances in canonical order to prevent deadlocks
            pairs = sorted(
                [(item.product_id, src.id, src), (item.product_id, dst.id, dst)],
                key=lambda p: (str(p[0]), str(p[1])),
            )
            locked = {}
            for _pid, wid, wh in pairs:
                locked[wid] = _lock_balance(item.product, wh)

            src_bal = locked[src.id]
            dst_bal = locked[dst.id]
            unit_cost = src_bal.average_unit_cost or item.product.purchase_price

            _apply_movement(
                product=item.product,
                warehouse=src,
                movement_type=StockMovement.MovementType.TRANSFER_OUT,
                quantity_delta=-qty,
                unit_cost=unit_cost,
                reference_type="StockTransfer",
                reference_id=locked_transfer.id,
                reference_number=locked_transfer.transfer_number,
                notes=f"Transfer out to {dst.code}",
                actor_user=actor_user,
                balance_override=src_bal,
            )

            # Track incoming stock in-transit at destination without adding to on-hand yet
            dst_bal.quantity_in_transit += qty
            dst_bal.save(update_fields=["quantity_in_transit", "updated_at"])

            item.dispatched_quantity = qty
            item.unit_cost = unit_cost
            item.save(update_fields=["dispatched_quantity", "unit_cost"])

        locked_transfer.status = StockTransfer.Status.IN_TRANSIT
        locked_transfer.dispatched_at = timezone.now()
        locked_transfer.save(update_fields=["status", "dispatched_at", "updated_at"])
        return locked_transfer


def receive_warehouse_transfer(
    *, transfer: StockTransfer, receipts: dict, actor_user=None
) -> StockTransfer:
    """Receive in-transit items (partial or full) into destination warehouse.

    `receipts`: mapping of `product_id` (str or UUID) -> quantity to receive now.
    """
    with tenant_atomic():
        locked_transfer = (
            StockTransfer.objects.select_for_update()
            .select_related("source_warehouse", "destination_warehouse")
            .get(pk=transfer.pk)
        )
        if locked_transfer.status not in (
            StockTransfer.Status.IN_TRANSIT,
            StockTransfer.Status.PARTIALLY_RECEIVED,
        ):
            raise InventoryError("Only in-transit or partially received transfers can be received.")

        dst = locked_transfer.destination_warehouse
        src = locked_transfer.source_warehouse
        items = list(
            StockTransferItem.objects.select_related("product")
            .filter(transfer=locked_transfer)
            .order_by("product_id")
        )

        normalized = {str(k): _to_qty(v) for k, v in receipts.items() if _to_qty(v) > ZERO}
        if not normalized:
            raise InventoryError("Provide at least one positive receive quantity.")

        any_received = False
        for item in items:
            recv_qty = normalized.get(str(item.product_id), ZERO)
            if recv_qty <= ZERO:
                continue
            remaining = item.dispatched_quantity - item.received_quantity
            if recv_qty > remaining:
                raise InventoryError(
                    f"Cannot receive {recv_qty} of {item.product.sku}; only {remaining} in transit."
                )

            _apply_movement(
                product=item.product,
                warehouse=dst,
                movement_type=StockMovement.MovementType.TRANSFER_IN,
                quantity_delta=recv_qty,
                in_transit_delta=-recv_qty,
                unit_cost=item.unit_cost or item.product.purchase_price,
                recalculate_avg_cost=True,
                reference_type="StockTransfer",
                reference_id=locked_transfer.id,
                reference_number=locked_transfer.transfer_number,
                notes=f"Transfer received from {src.code}",
                actor_user=actor_user,
            )
            item.received_quantity += recv_qty
            item.save(update_fields=["received_quantity"])
            any_received = True

        if not any_received:
            raise InventoryError("No matching transfer items found for receipt quantities.")

        all_received = all(
            it.received_quantity >= it.dispatched_quantity for it in items
        )
        locked_transfer.status = (
            StockTransfer.Status.RECEIVED
            if all_received
            else StockTransfer.Status.PARTIALLY_RECEIVED
        )
        if all_received:
            locked_transfer.received_at = timezone.now()
        locked_transfer.save(update_fields=["status", "received_at", "updated_at"])
        return locked_transfer


def get_inventory_valuation(*, warehouse_id=None) -> dict:
    """Compute exact Decimal inventory valuation across all or one warehouse."""
    qs = StockBalance.objects.select_related("product", "warehouse")
    if warehouse_id:
        qs = qs.filter(warehouse_id=warehouse_id)

    agg = qs.aggregate(
        total_on_hand=Sum("quantity_on_hand"),
        total_reserved=Sum("quantity_reserved"),
        total_in_transit=Sum("quantity_in_transit"),
        total_value=Sum(
            ExpressionWrapper(
                F("quantity_on_hand") * F("average_unit_cost"),
                output_field=DecimalField(max_digits=22, decimal_places=4),
            )
        ),
    )
    return {
        "total_on_hand": (agg["total_on_hand"] or ZERO).quantize(FOUR_PLACES),
        "total_reserved": (agg["total_reserved"] or ZERO).quantize(FOUR_PLACES),
        "total_in_transit": (agg["total_in_transit"] or ZERO).quantize(FOUR_PLACES),
        "total_value": (agg["total_value"] or ZERO).quantize(TWO_PLACES),
    }


def get_low_stock_products():
    """Return active products whose aggregate on-hand stock <= min_stock_level.

    Uses Coalesce so out-of-stock products with zero StockBalance rows are included.
    """
    return (
        Product.objects.filter(is_active=True, min_stock_level__gt=0)
        .annotate(
            total_on_hand=Coalesce(
                Sum("stock_balances__quantity_on_hand"),
                Value(ZERO),
                output_field=DecimalField(max_digits=18, decimal_places=4),
            )
        )
        .filter(total_on_hand__lte=F("min_stock_level"))
        .select_related("category", "unit")
    )
