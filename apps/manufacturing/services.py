"""Atomic business logic for BOM versioning and the 10-step Manufacturing workflow."""
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.employees.models import TenantAuditLog
from apps.inventory.models import StockBalance, StockMovement
from apps.inventory.services import (
    InventoryError,
    dispatch_stock,
    next_doc_number,
    receive_stock,
)

from .models import (
    BillOfMaterials,
    BillOfMaterialsItem,
    ProductionOrder,
    ProductionOrderMaterial,
    ProductionOutputRecord,
)

FOUR_PLACES = Decimal("0.0001")
TWO_PLACES = Decimal("0.01")
ZERO = Decimal("0.0000")


def _q4(val) -> Decimal:
    return Decimal(str(val)).quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)


def _q2(val) -> Decimal:
    return Decimal(str(val)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def create_bom(
    *,
    finished_product,
    name: str,
    items_data: list[dict],
    output_quantity=Decimal("1.0000"),
    expected_wastage_pct=Decimal("0.00"),
    labor_cost_per_batch=Decimal("0.00"),
    overhead_cost_per_batch=Decimal("0.00"),
    notes: str = "",
    actor_user=None,
) -> BillOfMaterials:
    if not items_data:
        raise InventoryError("A Bill of Materials must include at least one raw material.")

    with transaction.atomic():
        max_ver = (
            BillOfMaterials.objects.filter(finished_product=finished_product).aggregate(
                max_v=Max("version")
            )["max_v"]
            or 0
        )
        version = max_ver + 1
        code = f"BOM-{finished_product.sku}-V{version}"[:40]
        bom = BillOfMaterials.objects.create(
            code=code,
            name=name,
            finished_product=finished_product,
            version=version,
            output_quantity=_q4(output_quantity),
            expected_wastage_pct=_q2(expected_wastage_pct),
            labor_cost_per_batch=_q2(labor_cost_per_batch),
            overhead_cost_per_batch=_q2(overhead_cost_per_batch),
            notes=notes,
            created_by_user_id=getattr(actor_user, "id", None),
            created_by_email=getattr(actor_user, "email", "") or "",
        )
        for line in items_data:
            raw_mat = line["raw_material"]
            if raw_mat.id == finished_product.id:
                raise InventoryError("A finished product cannot list itself as a raw material.")
            BillOfMaterialsItem.objects.create(
                bom=bom,
                raw_material=raw_mat,
                quantity_per_batch=_q4(line["quantity_per_batch"]),
                wastage_percentage=_q2(line.get("wastage_percentage") or 0),
                notes=line.get("notes", ""),
            )
        return bom


def clone_bom_new_version(*, bom: BillOfMaterials, actor_user=None) -> BillOfMaterials:
    items_data = [
        {
            "raw_material": it.raw_material,
            "quantity_per_batch": it.quantity_per_batch,
            "wastage_percentage": it.wastage_percentage,
            "notes": it.notes,
        }
        for it in bom.items.select_related("raw_material").all()
    ]
    return create_bom(
        finished_product=bom.finished_product,
        name=f"{bom.name} (v{bom.version + 1})",
        items_data=items_data,
        output_quantity=bom.output_quantity,
        expected_wastage_pct=bom.expected_wastage_pct,
        labor_cost_per_batch=bom.labor_cost_per_batch,
        overhead_cost_per_batch=bom.overhead_cost_per_batch,
        notes=bom.notes,
        actor_user=actor_user,
    )


def calculate_required_quantity(
    *, qty_per_batch: Decimal, bom_output_qty: Decimal, planned_qty: Decimal, wastage_pct: Decimal
) -> Decimal:
    """Compute gross raw material required including line-level wastage allowance."""
    multiplier = _q4(planned_qty) / _q4(bom_output_qty)
    base_req = _q4(qty_per_batch) * multiplier
    wastage_factor = Decimal("1.0000") + (_q2(wastage_pct) / Decimal("100.00"))
    return (base_req * wastage_factor).quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)


def create_production_order(
    *,
    bom: BillOfMaterials,
    raw_material_warehouse,
    finished_goods_warehouse,
    planned_quantity,
    scheduled_date=None,
    notes: str = "",
    actor_user=None,
) -> ProductionOrder:
    """Create a production order, load BOM, and calculate required raw materials."""
    planned_qty = _q4(planned_quantity)
    if planned_qty <= ZERO:
        raise InventoryError("Planned quantity must be greater than zero.")

    bom_items = list(bom.items.select_related("raw_material").all())
    if not bom_items:
        raise InventoryError("Selected BOM has no raw material items.")

    multiplier = planned_qty / bom.output_quantity
    labor_est = _q2(bom.labor_cost_per_batch * multiplier)
    overhead_est = _q2(bom.overhead_cost_per_batch * multiplier)

    with transaction.atomic():
        order = ProductionOrder.objects.create(
            order_number=next_doc_number("PRD"),
            finished_product=bom.finished_product,
            bom=bom,
            raw_material_warehouse=raw_material_warehouse,
            finished_goods_warehouse=finished_goods_warehouse,
            planned_quantity=planned_qty,
            status=ProductionOrder.Status.PLANNED,
            labor_cost=labor_est,
            overhead_cost=overhead_est,
            total_cost=labor_est + overhead_est,
            scheduled_date=scheduled_date or timezone.localdate(),
            notes=notes,
            created_by_user_id=getattr(actor_user, "id", None),
            created_by_email=getattr(actor_user, "email", "") or "",
        )
        for item in bom_items:
            req_qty = calculate_required_quantity(
                qty_per_batch=item.quantity_per_batch,
                bom_output_qty=bom.output_quantity,
                planned_qty=planned_qty,
                wastage_pct=item.wastage_percentage,
            )
            ProductionOrderMaterial.objects.create(
                production_order=order,
                raw_material=item.raw_material,
                required_quantity=req_qty,
                unit_cost=item.raw_material.purchase_price,
            )
        return order


def check_material_availability(order: ProductionOrder) -> list[dict]:
    """Return available vs required quantity and shortage for each raw material."""
    report = []
    for mat in order.materials.select_related("raw_material").all():
        bal = StockBalance.objects.filter(
            product=mat.raw_material, warehouse=order.raw_material_warehouse
        ).first()
        available = bal.available_quantity if bal else ZERO
        pending = mat.pending_issue_quantity
        shortage = max(ZERO, pending - available)
        report.append(
            {
                "material_id": str(mat.raw_material_id),
                "sku": mat.raw_material.sku,
                "name": mat.raw_material.name,
                "required_quantity": str(mat.required_quantity),
                "issued_quantity": str(mat.issued_quantity),
                "pending_issue_quantity": str(pending),
                "available_quantity": str(available),
                "shortage": str(shortage),
                "sufficient": shortage == ZERO,
            }
        )
    return report


def issue_raw_materials(*, order: ProductionOrder, actor_user=None) -> ProductionOrder:
    """Atomically issue all pending raw materials from raw_material_warehouse."""
    with transaction.atomic():
        locked = (
            ProductionOrder.objects.select_for_update()
            .select_related("raw_material_warehouse")
            .get(pk=order.pk)
        )
        if locked.status in (
            ProductionOrder.Status.COMPLETED,
            ProductionOrder.Status.CANCELLED,
        ):
            raise InventoryError("Cannot issue materials for completed or cancelled orders.")

        materials = list(
            ProductionOrderMaterial.objects.select_for_update()
            .select_related("raw_material")
            .filter(production_order=locked)
            .order_by("raw_material_id")
        )
        added_cost = Decimal("0.00")
        issued_any = False

        for mat in materials:
            pending = mat.pending_issue_quantity
            if pending <= ZERO:
                continue
            _bal, mov = dispatch_stock(
                product=mat.raw_material,
                warehouse=locked.raw_material_warehouse,
                quantity=pending,
                movement_type=StockMovement.MovementType.MANUFACTURING_ISSUE,
                reference_type="ProductionOrder",
                reference_id=locked.id,
                reference_number=locked.order_number,
                notes=f"Material issued for {locked.order_number}",
                actor_user=actor_user,
            )
            mat.issued_quantity += pending
            mat.unit_cost = mov.unit_cost
            mat.total_cost += mov.total_cost
            mat.save(update_fields=["issued_quantity", "unit_cost", "total_cost"])
            added_cost += mov.total_cost
            issued_any = True

        if not issued_any:
            raise InventoryError("All required raw materials have already been issued.")

        locked.material_cost += added_cost
        locked.total_cost = locked.material_cost + locked.labor_cost + locked.overhead_cost
        if locked.status in (ProductionOrder.Status.DRAFT, ProductionOrder.Status.PLANNED):
            locked.status = ProductionOrder.Status.IN_PROGRESS
            locked.started_at = timezone.now()
        locked.save(
            update_fields=["material_cost", "total_cost", "status", "started_at", "updated_at"]
        )
        return locked


def record_production_output(
    *,
    order: ProductionOrder,
    good_quantity,
    wastage_quantity=Decimal("0.0000"),
    notes: str = "",
    actor_user=None,
) -> ProductionOutputRecord:
    """Record partial or full production output, wastage, unit cost, and finished goods receipt."""
    good_qty = _q4(good_quantity)
    waste_qty = _q4(wastage_quantity or 0)
    if good_qty <= ZERO and waste_qty <= ZERO:
        raise InventoryError("Provide positive good output or wastage quantity.")
    if good_qty < ZERO or waste_qty < ZERO:
        raise InventoryError("Output and wastage quantities cannot be negative.")

    with transaction.atomic():
        locked = (
            ProductionOrder.objects.select_for_update()
            .select_related("finished_product", "finished_goods_warehouse")
            .get(pk=order.pk)
        )
        if locked.status not in (
            ProductionOrder.Status.IN_PROGRESS,
            ProductionOrder.Status.PARTIALLY_COMPLETED,
        ):
            raise InventoryError("Issue raw materials before recording production output.")

        total_cost = locked.material_cost + locked.labor_cost + locked.overhead_cost
        new_total_good = locked.produced_quantity + good_qty
        unit_cost = (
            (total_cost / new_total_good).quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)
            if new_total_good > ZERO
            else ZERO
        )
        batch_cost = _q2(good_qty * unit_cost) if good_qty > ZERO else Decimal("0.00")

        output = ProductionOutputRecord.objects.create(
            production_order=locked,
            output_number=next_doc_number("OUT"),
            good_quantity=good_qty,
            wastage_quantity=waste_qty,
            batch_cost=batch_cost,
            unit_cost=unit_cost,
            notes=notes,
            recorded_by_user_id=getattr(actor_user, "id", None),
            recorded_by_email=getattr(actor_user, "email", "") or "",
        )

        if good_qty > ZERO:
            receive_stock(
                product=locked.finished_product,
                warehouse=locked.finished_goods_warehouse,
                quantity=good_qty,
                unit_cost=unit_cost,
                movement_type=StockMovement.MovementType.MANUFACTURING_OUTPUT,
                reference_type="ProductionOutput",
                reference_id=output.id,
                reference_number=output.output_number,
                notes=f"Finished output from {locked.order_number}",
                actor_user=actor_user,
            )

        locked.produced_quantity = new_total_good
        locked.wastage_quantity += waste_qty
        locked.total_cost = total_cost
        locked.unit_production_cost = unit_cost

        if locked.produced_quantity >= locked.planned_quantity:
            locked.status = ProductionOrder.Status.COMPLETED
            locked.completed_at = timezone.now()
        else:
            locked.status = ProductionOrder.Status.PARTIALLY_COMPLETED

        locked.save(
            update_fields=[
                "produced_quantity",
                "wastage_quantity",
                "total_cost",
                "unit_production_cost",
                "status",
                "completed_at",
                "updated_at",
            ]
        )

        TenantAuditLog.objects.create(
            actor_user_id=getattr(actor_user, "id", None),
            actor_email=getattr(actor_user, "email", "") or "",
            action="manufacturing.output_recorded",
            resource_type="ProductionOrder",
            resource_id=str(locked.id),
            metadata={
                "order_number": locked.order_number,
                "good_quantity": str(good_qty),
                "wastage_quantity": str(waste_qty),
                "unit_cost": str(unit_cost),
                "status": locked.status,
            },
        )
        return output
