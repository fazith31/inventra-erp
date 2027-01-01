"""Atomic business logic for Purchase Orders, Approvals, Goods Receipts, and Supplier Payments."""
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from apps.employees.models import TenantAuditLog
from apps.inventory.models import StockMovement
from apps.inventory.services import InventoryError, next_doc_number, receive_stock
from apps.suppliers.models import Supplier

from .models import (
    GoodsReceipt,
    GoodsReceiptItem,
    PurchaseOrder,
    PurchaseOrderItem,
    SupplierPayment,
)

TWO_PLACES = Decimal("0.01")
FOUR_PLACES = Decimal("0.0001")
ZERO = Decimal("0.00")


def _q2(val) -> Decimal:
    return Decimal(str(val)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _q4(val) -> Decimal:
    return Decimal(str(val)).quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)


def compute_po_line_totals(*, quantity, unit_price, discount_amount, tax_percentage) -> dict:
    qty = _q4(quantity)
    price = _q2(unit_price)
    discount = _q2(discount_amount or 0)
    tax_pct = _q2(tax_percentage or 0)
    gross = _q2(qty * price)
    if discount > gross:
        raise InventoryError("Line discount cannot exceed line gross amount.")
    taxable = gross - discount
    tax_amount = _q2(taxable * tax_pct / Decimal("100.00"))
    line_total = _q2(taxable + tax_amount)
    return {
        "gross": gross,
        "discount": discount,
        "taxable": taxable,
        "tax_amount": tax_amount,
        "line_total": line_total,
    }


def create_purchase_order(
    *,
    supplier,
    warehouse,
    items_data: list[dict],
    expected_date=None,
    notes: str = "",
    actor_user=None,
) -> PurchaseOrder:
    """Create a Draft PO — intentionally NEVER modifies inventory."""
    if not items_data:
        raise InventoryError("Purchase order must contain at least one product line.")

    with transaction.atomic():
        po = PurchaseOrder.objects.create(
            po_number=next_doc_number("PO"),
            supplier=supplier,
            warehouse=warehouse,
            status=PurchaseOrder.Status.DRAFT,
            expected_date=expected_date,
            notes=notes,
            created_by_user_id=getattr(actor_user, "id", None),
            created_by_email=getattr(actor_user, "email", "") or "",
        )
        subtotal = ZERO
        discount_total = ZERO
        tax_total = ZERO
        grand_total = ZERO

        for row in items_data:
            product = row["product"]
            qty = _q4(row["quantity"])
            unit_price = _q2(
                row.get("unit_price") if row.get("unit_price") is not None else product.purchase_price
            )
            discount = _q2(row.get("discount_amount") or 0)
            tax_pct = _q2(
                row.get("tax_percentage") if row.get("tax_percentage") is not None else product.tax_percentage
            )
            calc = compute_po_line_totals(
                quantity=qty,
                unit_price=unit_price,
                discount_amount=discount,
                tax_percentage=tax_pct,
            )
            PurchaseOrderItem.objects.create(
                purchase_order=po,
                product=product,
                quantity=qty,
                unit_price=unit_price,
                discount_amount=calc["discount"],
                tax_percentage=tax_pct,
                tax_amount=calc["tax_amount"],
                line_total=calc["line_total"],
            )
            subtotal += calc["gross"]
            discount_total += calc["discount"]
            tax_total += calc["tax_amount"]
            grand_total += calc["line_total"]

        po.subtotal = subtotal
        po.discount_total = discount_total
        po.tax_total = tax_total
        po.grand_total = grand_total
        po.save(
            update_fields=["subtotal", "discount_total", "tax_total", "grand_total", "updated_at"]
        )
        return po


def submit_po_for_approval(*, po: PurchaseOrder, actor_user=None) -> PurchaseOrder:
    with transaction.atomic():
        locked = PurchaseOrder.objects.select_for_update().get(pk=po.pk)
        if locked.status != PurchaseOrder.Status.DRAFT:
            raise InventoryError("Only draft purchase orders can be submitted for approval.")
        locked.status = PurchaseOrder.Status.PENDING_APPROVAL
        locked.save(update_fields=["status", "updated_at"])
        return locked


def approve_purchase_order(*, po: PurchaseOrder, actor_user=None) -> PurchaseOrder:
    """Approve a PO — STILL does not increase inventory until goods are received."""
    with transaction.atomic():
        locked = PurchaseOrder.objects.select_for_update().get(pk=po.pk)
        if locked.status != PurchaseOrder.Status.PENDING_APPROVAL:
            raise InventoryError("Only pending-approval purchase orders can be approved.")
        locked.status = PurchaseOrder.Status.APPROVED
        locked.approved_by_user_id = getattr(actor_user, "id", None)
        locked.approved_by_email = getattr(actor_user, "email", "") or ""
        locked.approved_at = timezone.now()
        locked.save(
            update_fields=[
                "status",
                "approved_by_user_id",
                "approved_by_email",
                "approved_at",
                "updated_at",
            ]
        )
        TenantAuditLog.objects.create(
            actor_user_id=getattr(actor_user, "id", None),
            actor_email=getattr(actor_user, "email", "") or "",
            action="purchase.approved",
            resource_type="PurchaseOrder",
            resource_id=str(locked.id),
            metadata={"po_number": locked.po_number, "grand_total": str(locked.grand_total)},
        )
        return locked


def reject_purchase_order(
    *, po: PurchaseOrder, reason: str = "", actor_user=None
) -> PurchaseOrder:
    with transaction.atomic():
        locked = PurchaseOrder.objects.select_for_update().get(pk=po.pk)
        if locked.status != PurchaseOrder.Status.PENDING_APPROVAL:
            raise InventoryError("Only pending-approval purchase orders can be rejected.")
        locked.status = PurchaseOrder.Status.REJECTED
        locked.rejection_reason = reason
        locked.save(update_fields=["status", "rejection_reason", "updated_at"])
        return locked


def post_goods_receipt(
    *,
    po: PurchaseOrder,
    receipt_lines: list[dict],
    supplier_invoice_ref: str = "",
    notes: str = "",
    actor_user=None,
) -> GoodsReceipt:
    """Receive goods (partial or full) against an approved/partially-received PO.

    - Only `accepted_quantity` increases warehouse inventory (via `receive_stock`).
    - Damaged & rejected quantities are tracked for supplier performance metrics.
    - Increments `Supplier.outstanding_balance` by the accepted receipt value (incl. tax).
    """
    if not receipt_lines:
        raise InventoryError("Goods receipt must include at least one line.")

    with transaction.atomic():
        locked_po = (
            PurchaseOrder.objects.select_for_update()
            .select_related("supplier", "warehouse")
            .get(pk=po.pk)
        )
        if locked_po.status not in (
            PurchaseOrder.Status.APPROVED,
            PurchaseOrder.Status.PARTIALLY_RECEIVED,
        ):
            raise InventoryError(
                "Goods can only be received against approved or partially received purchase orders."
            )

        po_items = {
            str(it.id): it
            for it in PurchaseOrderItem.objects.select_for_update()
            .select_related("product")
            .filter(purchase_order=locked_po)
        }

        grn = GoodsReceipt.objects.create(
            grn_number=next_doc_number("GRN"),
            purchase_order=locked_po,
            warehouse=locked_po.warehouse,
            supplier_invoice_ref=supplier_invoice_ref,
            notes=notes,
            received_by_user_id=getattr(actor_user, "id", None),
            received_by_email=getattr(actor_user, "email", "") or "",
        )

        total_accepted_value = ZERO
        any_activity = False

        for line in receipt_lines:
            po_item = po_items.get(str(line["po_item_id"]))
            if po_item is None:
                raise InventoryError("Receipt references a line item not on this purchase order.")

            accepted = _q4(line.get("accepted_quantity") or 0)
            damaged = _q4(line.get("damaged_quantity") or 0)
            rejected = _q4(line.get("rejected_quantity") or 0)

            if accepted < 0 or damaged < 0 or rejected < 0:
                raise InventoryError("Receipt quantities cannot be negative.")
            if accepted == 0 and damaged == 0 and rejected == 0:
                continue

            if accepted > po_item.pending_quantity:
                raise InventoryError(
                    f"Cannot accept {accepted} of {po_item.product.sku}; "
                    f"only {po_item.pending_quantity} pending."
                )

            effective_unit_cost = (
                po_item.line_total / po_item.quantity
                if po_item.quantity > 0
                else po_item.unit_price
            ).quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)
            net_unit_cost = (
                (po_item.unit_price * po_item.quantity - po_item.discount_amount) / po_item.quantity
                if po_item.quantity > 0
                else po_item.unit_price
            ).quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)

            line_value = _q2(accepted * effective_unit_cost)
            GoodsReceiptItem.objects.create(
                goods_receipt=grn,
                po_item=po_item,
                product=po_item.product,
                accepted_quantity=accepted,
                damaged_quantity=damaged,
                rejected_quantity=rejected,
                unit_cost=net_unit_cost,
                line_value=line_value,
                notes=line.get("notes", ""),
            )

            if accepted > 0:
                receive_stock(
                    product=po_item.product,
                    warehouse=locked_po.warehouse,
                    quantity=accepted,
                    unit_cost=net_unit_cost,
                    movement_type=StockMovement.MovementType.PURCHASE_RECEIPT,
                    reference_type="GoodsReceipt",
                    reference_id=grn.id,
                    reference_number=grn.grn_number,
                    notes=f"GRN for {locked_po.po_number}",
                    actor_user=actor_user,
                )
                po_item.received_quantity += accepted
                total_accepted_value += line_value

            if damaged > 0:
                po_item.damaged_quantity += damaged

            po_item.save(update_fields=["received_quantity", "damaged_quantity"])
            any_activity = True

        if not any_activity:
            raise InventoryError("At least one receipt line must have a positive quantity.")

        grn.total_accepted_value = total_accepted_value
        grn.save(update_fields=["total_accepted_value"])

        # Update supplier outstanding balance for accepted goods
        if total_accepted_value > ZERO:
            supplier = Supplier.objects.select_for_update().get(pk=locked_po.supplier_id)
            supplier.outstanding_balance += total_accepted_value
            supplier.save(update_fields=["outstanding_balance", "updated_at"])

        all_received = all(
            it.received_quantity >= it.quantity for it in po_items.values()
        )
        locked_po.status = (
            PurchaseOrder.Status.RECEIVED
            if all_received
            else PurchaseOrder.Status.PARTIALLY_RECEIVED
        )
        locked_po.save(update_fields=["status", "updated_at"])

        TenantAuditLog.objects.create(
            actor_user_id=getattr(actor_user, "id", None),
            actor_email=getattr(actor_user, "email", "") or "",
            action="purchase.goods_received",
            resource_type="GoodsReceipt",
            resource_id=str(grn.id),
            metadata={
                "po_number": locked_po.po_number,
                "grn_number": grn.grn_number,
                "accepted_value": str(total_accepted_value),
                "po_status": locked_po.status,
            },
        )
        return grn


def record_supplier_payment(
    *,
    supplier,
    amount,
    purchase_order=None,
    payment_method: str = SupplierPayment.Method.BANK_TRANSFER,
    reference: str = "",
    notes: str = "",
    actor_user=None,
) -> SupplierPayment:
    pay_amount = _q2(amount)
    if pay_amount <= ZERO:
        raise InventoryError("Payment amount must be greater than zero.")
    with transaction.atomic():
        locked_sup = Supplier.objects.select_for_update().get(pk=supplier.pk)
        payment = SupplierPayment.objects.create(
            payment_number=next_doc_number("SPAY"),
            supplier=locked_sup,
            purchase_order=purchase_order,
            amount=pay_amount,
            payment_method=payment_method,
            reference=reference,
            notes=notes,
            created_by_user_id=getattr(actor_user, "id", None),
            created_by_email=getattr(actor_user, "email", "") or "",
        )
        locked_sup.outstanding_balance = max(ZERO, locked_sup.outstanding_balance - pay_amount)
        locked_sup.save(update_fields=["outstanding_balance", "updated_at"])
        return payment
