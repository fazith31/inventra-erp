"""Atomic business logic for Sales Orders, Reservations, Shipments, Returns & Invoices."""
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from apps.customers.models import Customer
from apps.employees.models import CompanySettings, TenantAuditLog
from apps.inventory.models import StockMovement
from apps.inventory.services import (
    InventoryError,
    dispatch_stock,
    next_doc_number,
    receive_stock,
    release_stock,
    reserve_stock,
)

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

TWO_PLACES = Decimal("0.01")
FOUR_PLACES = Decimal("0.0001")
ZERO = Decimal("0.00")


def _q2(val) -> Decimal:
    return Decimal(str(val)).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _q4(val) -> Decimal:
    return Decimal(str(val)).quantize(FOUR_PLACES, rounding=ROUND_HALF_UP)


def _next_invoice_number() -> tuple[str, CompanySettings | None]:
    settings_obj = CompanySettings.objects.select_for_update().first()
    if settings_obj:
        inv_num = f"{settings_obj.invoice_prefix}{settings_obj.next_invoice_number:06d}"
        settings_obj.next_invoice_number += 1
        settings_obj.save(update_fields=["next_invoice_number", "updated_at"])
        return inv_num, settings_obj
    return next_doc_number("INV"), None


def create_sales_order(
    *,
    customer,
    warehouse,
    items_data: list[dict],
    expected_dispatch_date=None,
    notes: str = "",
    actor_user=None,
) -> SalesOrder:
    """Create a Draft sales order (does NOT reserve or deduct stock yet)."""
    if not items_data:
        raise InventoryError("Sales order must contain at least one product line.")

    with transaction.atomic():
        so = SalesOrder.objects.create(
            so_number=next_doc_number("SO"),
            customer=customer,
            warehouse=warehouse,
            status=SalesOrder.Status.DRAFT,
            expected_dispatch_date=expected_dispatch_date,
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
                row.get("unit_price") if row.get("unit_price") is not None else product.selling_price
            )
            discount = _q2(row.get("discount_amount") or 0)
            tax_pct = _q2(
                row.get("tax_percentage") if row.get("tax_percentage") is not None else product.tax_percentage
            )
            gross = _q2(qty * unit_price)
            if discount > gross:
                raise InventoryError(f"Discount exceeds gross amount for {product.sku}.")
            taxable = gross - discount
            tax_amt = _q2(taxable * tax_pct / Decimal("100.00"))
            line_total = _q2(taxable + tax_amt)

            SalesOrderItem.objects.create(
                sales_order=so,
                product=product,
                quantity=qty,
                unit_price=unit_price,
                discount_amount=discount,
                tax_percentage=tax_pct,
                tax_amount=tax_amt,
                line_total=line_total,
            )
            subtotal += gross
            discount_total += discount
            tax_total += tax_amt
            grand_total += line_total

        so.subtotal = subtotal
        so.discount_total = discount_total
        so.tax_total = tax_total
        so.grand_total = grand_total
        so.save(
            update_fields=["subtotal", "discount_total", "tax_total", "grand_total", "updated_at"]
        )
        return so


def confirm_sales_order(*, so: SalesOrder, actor_user=None) -> SalesOrder:
    """Confirm a SalesOrder and atomically RESERVE available inventory."""
    with transaction.atomic():
        locked_so = (
            SalesOrder.objects.select_for_update()
            .select_related("warehouse")
            .get(pk=so.pk)
        )
        if locked_so.status != SalesOrder.Status.DRAFT:
            raise InventoryError("Only draft sales orders can be confirmed.")

        items = list(
            SalesOrderItem.objects.select_for_update()
            .select_related("product")
            .filter(sales_order=locked_so)
            .order_by("product_id")
        )
        for item in items:
            reserve_stock(
                product=item.product,
                warehouse=locked_so.warehouse,
                quantity=item.quantity,
                reference_type="SalesOrder",
                reference_id=locked_so.id,
                reference_number=locked_so.so_number,
                notes=f"Reserved for {locked_so.so_number}",
                actor_user=actor_user,
            )
            item.reserved_quantity = item.quantity
            item.save(update_fields=["reserved_quantity"])

        locked_so.status = SalesOrder.Status.CONFIRMED
        locked_so.confirmed_at = timezone.now()
        locked_so.save(update_fields=["status", "confirmed_at", "updated_at"])
        TenantAuditLog.objects.create(
            actor_user_id=getattr(actor_user, "id", None),
            actor_email=getattr(actor_user, "email", "") or "",
            action="sales.confirmed",
            resource_type="SalesOrder",
            resource_id=str(locked_so.id),
            metadata={"so_number": locked_so.so_number, "grand_total": str(locked_so.grand_total)},
        )
        return locked_so


def mark_sales_order_processing(*, so: SalesOrder) -> SalesOrder:
    with transaction.atomic():
        locked_so = SalesOrder.objects.select_for_update().get(pk=so.pk)
        if locked_so.status != SalesOrder.Status.CONFIRMED:
            raise InventoryError("Only confirmed sales orders can move to processing.")
        locked_so.status = SalesOrder.Status.PROCESSING
        locked_so.save(update_fields=["status", "updated_at"])
        return locked_so


def create_shipment(
    *,
    so: SalesOrder,
    shipment_lines: list[dict],
    carrier: str = "",
    tracking_number: str = "",
    notes: str = "",
    actor_user=None,
) -> Shipment:
    """Dispatch full or partial shipment, deducting on-hand stock & releasing reservation."""
    if not shipment_lines:
        raise InventoryError("Shipment must contain at least one item.")

    with transaction.atomic():
        locked_so = (
            SalesOrder.objects.select_for_update()
            .select_related("warehouse")
            .get(pk=so.pk)
        )
        if locked_so.status not in (
            SalesOrder.Status.CONFIRMED,
            SalesOrder.Status.PROCESSING,
            SalesOrder.Status.PARTIALLY_DISPATCHED,
        ):
            raise InventoryError("Only confirmed, processing, or partially dispatched orders can be shipped.")

        so_items = {
            str(it.id): it
            for it in SalesOrderItem.objects.select_for_update()
            .select_related("product")
            .filter(sales_order=locked_so)
        }

        shipment = Shipment.objects.create(
            shipment_number=next_doc_number("SHP"),
            sales_order=locked_so,
            warehouse=locked_so.warehouse,
            carrier=carrier,
            tracking_number=tracking_number,
            notes=notes,
            dispatched_by_user_id=getattr(actor_user, "id", None),
            dispatched_by_email=getattr(actor_user, "email", "") or "",
        )

        dispatched_any = False
        for line in shipment_lines:
            so_item = so_items.get(str(line["so_item_id"]))
            if so_item is None:
                raise InventoryError("Shipment line does not belong to this sales order.")
            qty = _q4(line["quantity"])
            if qty <= 0:
                continue
            if qty > so_item.pending_dispatch_quantity:
                raise InventoryError(
                    f"Cannot dispatch {qty} of {so_item.product.sku}; "
                    f"only {so_item.pending_dispatch_quantity} pending."
                )

            release_res = so_item.reserved_quantity >= qty
            dispatch_stock(
                product=so_item.product,
                warehouse=locked_so.warehouse,
                quantity=qty,
                release_reserved=release_res,
                movement_type=StockMovement.MovementType.SALES_DISPATCH,
                reference_type="Shipment",
                reference_id=shipment.id,
                reference_number=shipment.shipment_number,
                notes=f"Dispatched for {locked_so.so_number}",
                actor_user=actor_user,
            )
            ShipmentItem.objects.create(
                shipment=shipment, so_item=so_item, product=so_item.product, quantity=qty
            )
            so_item.dispatched_quantity += qty
            if release_res:
                so_item.reserved_quantity -= qty
            so_item.save(update_fields=["dispatched_quantity", "reserved_quantity"])
            dispatched_any = True

        if not dispatched_any:
            raise InventoryError("Provide at least one positive dispatch quantity.")

        all_dispatched = all(
            it.dispatched_quantity >= it.quantity for it in so_items.values()
        )
        locked_so.status = (
            SalesOrder.Status.DISPATCHED
            if all_dispatched
            else SalesOrder.Status.PARTIALLY_DISPATCHED
        )
        locked_so.save(update_fields=["status", "updated_at"])
        return shipment


def cancel_sales_order(*, so: SalesOrder, actor_user=None) -> SalesOrder:
    """Cancel order prior to full dispatch and release all remaining reservations."""
    with transaction.atomic():
        locked_so = (
            SalesOrder.objects.select_for_update()
            .select_related("warehouse")
            .get(pk=so.pk)
        )
        if locked_so.status in (
            SalesOrder.Status.DISPATCHED,
            SalesOrder.Status.CANCELLED,
        ):
            raise InventoryError("Dispatched or already cancelled orders cannot be cancelled.")

        items = list(
            SalesOrderItem.objects.select_for_update()
            .select_related("product")
            .filter(sales_order=locked_so)
        )
        for item in items:
            if item.reserved_quantity > 0:
                release_stock(
                    product=item.product,
                    warehouse=locked_so.warehouse,
                    quantity=item.reserved_quantity,
                    reference_type="SalesOrder",
                    reference_id=locked_so.id,
                    reference_number=locked_so.so_number,
                    notes=f"Released on cancellation of {locked_so.so_number}",
                    actor_user=actor_user,
                )
                item.reserved_quantity = Decimal("0.0000")
                item.save(update_fields=["reserved_quantity"])

        locked_so.status = SalesOrder.Status.CANCELLED
        locked_so.cancelled_at = timezone.now()
        locked_so.save(update_fields=["status", "cancelled_at", "updated_at"])
        return locked_so


def process_sales_return(
    *,
    so: SalesOrder,
    return_lines: list[dict],
    reason: str = "",
    actor_user=None,
) -> SalesReturn:
    """Record returned items and restock inventory for restockable lines."""
    if not return_lines:
        raise InventoryError("Sales return must include at least one line.")

    with transaction.atomic():
        locked_so = (
            SalesOrder.objects.select_for_update()
            .select_related("warehouse", "customer")
            .get(pk=so.pk)
        )
        so_items = {
            str(it.id): it
            for it in SalesOrderItem.objects.select_for_update()
            .select_related("product")
            .filter(sales_order=locked_so)
        }
        sret = SalesReturn.objects.create(
            return_number=next_doc_number("RET"),
            sales_order=locked_so,
            warehouse=locked_so.warehouse,
            reason=reason,
            processed_by_user_id=getattr(actor_user, "id", None),
            processed_by_email=getattr(actor_user, "email", "") or "",
        )
        total_credit = ZERO

        for line in return_lines:
            so_item = so_items.get(str(line["so_item_id"]))
            if so_item is None:
                raise InventoryError("Return references an item not on this sales order.")
            qty = _q4(line["quantity"])
            max_returnable = so_item.dispatched_quantity - so_item.returned_quantity
            if qty <= 0 or qty > max_returnable:
                raise InventoryError(
                    f"Cannot return {qty} of {so_item.product.sku}; max returnable is {max_returnable}."
                )
            restock = bool(line.get("restock", True))
            unit_credit = (
                so_item.line_total / so_item.quantity if so_item.quantity > 0 else so_item.unit_price
            )
            credit_amount = _q2(qty * unit_credit)

            SalesReturnItem.objects.create(
                sales_return=sret,
                so_item=so_item,
                product=so_item.product,
                quantity=qty,
                restock=restock,
                credit_amount=credit_amount,
                notes=line.get("notes", ""),
            )
            if restock:
                receive_stock(
                    product=so_item.product,
                    warehouse=locked_so.warehouse,
                    quantity=qty,
                    unit_cost=so_item.product.purchase_price,
                    movement_type=StockMovement.MovementType.SALES_RETURN,
                    reference_type="SalesReturn",
                    reference_id=sret.id,
                    reference_number=sret.return_number,
                    notes=f"Customer return from {locked_so.so_number}",
                    actor_user=actor_user,
                )
            so_item.returned_quantity += qty
            so_item.save(update_fields=["returned_quantity"])
            total_credit += credit_amount

        sret.total_credit_amount = total_credit
        sret.save(update_fields=["total_credit_amount"])

        # Reduce customer outstanding balance by return credit
        if total_credit > ZERO:
            customer = Customer.objects.select_for_update().get(pk=locked_so.customer_id)
            customer.outstanding_balance = max(ZERO, customer.outstanding_balance - total_credit)
            customer.save(update_fields=["outstanding_balance", "updated_at"])
        return sret


def generate_invoice_from_sales_order(
    *, so: SalesOrder, notes: str = "", actor_user=None
) -> Invoice:
    """Auto-generate a numbered commercial Invoice from a SalesOrder."""
    with transaction.atomic():
        locked_so = (
            SalesOrder.objects.select_for_update()
            .select_related("customer")
            .get(pk=so.pk)
        )
        if locked_so.status == SalesOrder.Status.CANCELLED:
            raise InventoryError("Cannot invoice a cancelled sales order.")
        existing = locked_so.invoices.exclude(payment_status=Invoice.PaymentStatus.CANCELLED).first()
        if existing:
            return existing

        inv_number, settings_obj = _next_invoice_number()
        customer = Customer.objects.select_for_update().get(pk=locked_so.customer_id)
        inv_date = timezone.localdate()
        due_date = inv_date + timedelta(days=customer.payment_terms_days or 30)

        company_snapshot = {
            "name": settings_obj.company_name if settings_obj else "",
            "legal_name": settings_obj.legal_name if settings_obj else "",
            "address": settings_obj.address if settings_obj else "",
            "email": settings_obj.email if settings_obj else "",
            "phone": settings_obj.phone if settings_obj else "",
            "tax_registration": settings_obj.tax_registration if settings_obj else "",
        }
        customer_snapshot = {
            "code": customer.code,
            "name": customer.name,
            "company_name": customer.company_name,
            "email": customer.email,
            "phone": customer.phone,
            "billing_address": customer.billing_address,
            "delivery_address": customer.delivery_address,
            "tax_id": customer.tax_id,
        }

        invoice = Invoice.objects.create(
            invoice_number=inv_number,
            sales_order=locked_so,
            customer=customer,
            invoice_date=inv_date,
            due_date=due_date,
            company_snapshot=company_snapshot,
            customer_snapshot=customer_snapshot,
            currency=settings_obj.currency if settings_obj else "INR",
            subtotal=locked_so.subtotal,
            discount_total=locked_so.discount_total,
            tax_total=locked_so.tax_total,
            grand_total=locked_so.grand_total,
            notes=notes or locked_so.notes,
            created_by_user_id=getattr(actor_user, "id", None),
            created_by_email=getattr(actor_user, "email", "") or "",
        )

        for item in locked_so.items.select_related("product").all():
            InvoiceItem.objects.create(
                invoice=invoice,
                product=item.product,
                product_sku=item.product.sku,
                product_name=item.product.name,
                quantity=item.quantity,
                unit_price=item.unit_price,
                discount_amount=item.discount_amount,
                tax_percentage=item.tax_percentage,
                tax_amount=item.tax_amount,
                line_total=item.line_total,
            )

        customer.outstanding_balance += invoice.grand_total
        customer.save(update_fields=["outstanding_balance", "updated_at"])
        return invoice


def record_invoice_payment(
    *,
    invoice: Invoice,
    amount,
    payment_method: str = InvoicePayment.Method.BANK_TRANSFER,
    reference: str = "",
    notes: str = "",
    actor_user=None,
) -> InvoicePayment:
    pay_amount = _q2(amount)
    if pay_amount <= ZERO:
        raise InventoryError("Payment amount must be greater than zero.")
    with transaction.atomic():
        locked_inv = (
            Invoice.objects.select_for_update()
            .select_related("customer")
            .get(pk=invoice.pk)
        )
        if locked_inv.payment_status == Invoice.PaymentStatus.CANCELLED:
            raise InventoryError("Cannot record payment for a cancelled invoice.")
        if pay_amount > locked_inv.balance_due:
            raise InventoryError(
                f"Payment amount {pay_amount} exceeds invoice balance due {locked_inv.balance_due}."
            )

        payment = InvoicePayment.objects.create(
            payment_number=next_doc_number("IPAY"),
            invoice=locked_inv,
            amount=pay_amount,
            payment_method=payment_method,
            reference=reference,
            notes=notes,
            created_by_user_id=getattr(actor_user, "id", None),
            created_by_email=getattr(actor_user, "email", "") or "",
        )
        locked_inv.amount_paid += pay_amount
        locked_inv.payment_status = (
            Invoice.PaymentStatus.PAID
            if locked_inv.amount_paid >= locked_inv.grand_total
            else Invoice.PaymentStatus.PARTIAL
        )
        locked_inv.save(update_fields=["amount_paid", "payment_status", "updated_at"])

        customer = Customer.objects.select_for_update().get(pk=locked_inv.customer_id)
        customer.outstanding_balance = max(ZERO, customer.outstanding_balance - pay_amount)
        customer.save(update_fields=["outstanding_balance", "updated_at"])
        return payment
