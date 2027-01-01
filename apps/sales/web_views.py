"""Session-authenticated ERP web UI views for Suppliers, Purchases, Customers, Sales & Invoices."""
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from apps.customers.models import Customer
from apps.inventory.models import Product
from apps.inventory.services import InventoryError, next_doc_number
from apps.purchases.models import GoodsReceipt, PurchaseOrder
from apps.purchases.services import (
    approve_purchase_order,
    create_purchase_order,
    post_goods_receipt,
    record_supplier_payment,
    submit_po_for_approval,
)
from apps.suppliers.models import Supplier
from apps.warehouses.models import Warehouse

from .models import Invoice, SalesOrder
from .pdf import invoice_pdf_response
from .services import (
    cancel_sales_order,
    confirm_sales_order,
    create_sales_order,
    create_shipment,
    generate_invoice_from_sales_order,
    process_sales_return,
    record_invoice_payment,
)


def _require_tenant(request):
    return getattr(request, "tenant_company", None)


@login_required
def suppliers_page_view(request):
    if not _require_tenant(request):
        return redirect("login")

    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "create_supplier":
                Supplier.objects.create(
                    code=(request.POST.get("code") or "").strip().upper()
                    or next_doc_number("SUP", width=4),
                    name=(request.POST.get("name") or "").strip(),
                    contact_person=(request.POST.get("contact_person") or "").strip(),
                    email=(request.POST.get("email") or "").strip(),
                    phone=(request.POST.get("phone") or "").strip(),
                    tax_id=(request.POST.get("tax_id") or "").strip(),
                    address=(request.POST.get("address") or "").strip(),
                    payment_terms=(request.POST.get("payment_terms") or "Net 30").strip(),
                )
                messages.success(request, "Supplier added.")
            elif action == "record_payment":
                supplier = get_object_or_404(Supplier, id=request.POST.get("supplier_id"))
                amt = Decimal(request.POST.get("amount") or "0")
                record_supplier_payment(
                    supplier=supplier,
                    amount=amt,
                    reference=(request.POST.get("reference") or "").strip(),
                    actor_user=request.user,
                )
                messages.success(request, f"Recorded payment of {amt} to {supplier.name}.")
        except (InventoryError, InvalidOperation, Exception) as exc:
            messages.error(request, str(exc))
        return redirect("suppliers-page")

    return render(
        request,
        "erp/suppliers.html",
        {"active_nav": "suppliers", "suppliers": Supplier.objects.all()[:200]},
    )


@login_required
def purchases_page_view(request):
    if not _require_tenant(request):
        return redirect("login")

    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "create_po":
                supplier = get_object_or_404(Supplier, id=request.POST.get("supplier"))
                warehouse = get_object_or_404(Warehouse, id=request.POST.get("warehouse"))
                product = get_object_or_404(Product, id=request.POST.get("product"))
                qty = Decimal(request.POST.get("quantity") or "0")
                price_raw = request.POST.get("unit_price") or ""
                unit_price = Decimal(price_raw) if price_raw else product.purchase_price
                po = create_purchase_order(
                    supplier=supplier,
                    warehouse=warehouse,
                    items_data=[{"product": product, "quantity": qty, "unit_price": unit_price}],
                    notes=(request.POST.get("notes") or "").strip(),
                    actor_user=request.user,
                )
                messages.success(request, f"Purchase Order {po.po_number} drafted (inventory unchanged).")
            elif action == "submit_po":
                po = get_object_or_404(PurchaseOrder, id=request.POST.get("po_id"))
                submit_po_for_approval(po=po, actor_user=request.user)
                messages.success(request, f"{po.po_number} submitted for approval.")
            elif action == "approve_po":
                po = get_object_or_404(PurchaseOrder, id=request.POST.get("po_id"))
                approve_purchase_order(po=po, actor_user=request.user)
                messages.success(request, f"{po.po_number} approved (inventory updates on receipt).")
            elif action == "receive_all":
                po = get_object_or_404(PurchaseOrder, id=request.POST.get("po_id"))
                lines = [
                    {
                        "po_item_id": it.id,
                        "accepted_quantity": it.pending_quantity,
                        "damaged_quantity": Decimal("0"),
                        "rejected_quantity": Decimal("0"),
                    }
                    for it in po.items.all()
                    if it.pending_quantity > 0
                ]
                grn = post_goods_receipt(po=po, receipt_lines=lines, actor_user=request.user)
                messages.success(request, f"Goods Receipt {grn.grn_number} posted; inventory updated.")
            elif action == "receive_partial":
                po = get_object_or_404(PurchaseOrder, id=request.POST.get("po_id"))
                po_item = po.items.first()
                accepted = Decimal(request.POST.get("accepted_quantity") or "0")
                damaged = Decimal(request.POST.get("damaged_quantity") or "0")
                rejected = Decimal(request.POST.get("rejected_quantity") or "0")
                grn = post_goods_receipt(
                    po=po,
                    receipt_lines=[
                        {
                            "po_item_id": po_item.id,
                            "accepted_quantity": accepted,
                            "damaged_quantity": damaged,
                            "rejected_quantity": rejected,
                        }
                    ],
                    supplier_invoice_ref=(request.POST.get("supplier_invoice_ref") or "").strip(),
                    actor_user=request.user,
                )
                messages.success(request, f"Partial GRN {grn.grn_number} posted ({accepted} accepted, {damaged} damaged).")
        except (InventoryError, InvalidOperation, Exception) as exc:
            messages.error(request, str(exc))
        return redirect("purchases-page")

    return render(
        request,
        "erp/purchases.html",
        {
            "active_nav": "purchases",
            "orders": PurchaseOrder.objects.select_related("supplier", "warehouse").prefetch_related(
                "items", "items__product"
            )[:100],
            "receipts": GoodsReceipt.objects.select_related("purchase_order", "warehouse")[:30],
            "suppliers": Supplier.objects.filter(is_active=True),
            "warehouses": Warehouse.objects.filter(is_active=True),
            "products": Product.objects.filter(is_active=True),
        },
    )


@login_required
def customers_page_view(request):
    if not _require_tenant(request):
        return redirect("login")

    if request.method == "POST":
        try:
            Customer.objects.create(
                code=(request.POST.get("code") or "").strip().upper()
                or next_doc_number("CUST", width=4),
                name=(request.POST.get("name") or "").strip(),
                company_name=(request.POST.get("company_name") or "").strip(),
                email=(request.POST.get("email") or "").strip(),
                phone=(request.POST.get("phone") or "").strip(),
                tax_id=(request.POST.get("tax_id") or "").strip(),
                billing_address=(request.POST.get("billing_address") or "").strip(),
                delivery_address=(request.POST.get("delivery_address") or "").strip(),
                payment_terms=(request.POST.get("payment_terms") or "Net 30").strip(),
            )
            messages.success(request, "Customer added.")
        except Exception as exc:
            messages.error(request, str(exc))
        return redirect("customers-page")

    return render(
        request,
        "erp/customers.html",
        {"active_nav": "customers", "customers": Customer.objects.all()[:200]},
    )


@login_required
def sales_page_view(request):
    if not _require_tenant(request):
        return redirect("login")

    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "create_so":
                customer = get_object_or_404(Customer, id=request.POST.get("customer"))
                warehouse = get_object_or_404(Warehouse, id=request.POST.get("warehouse"))
                product = get_object_or_404(Product, id=request.POST.get("product"))
                qty = Decimal(request.POST.get("quantity") or "0")
                price_raw = request.POST.get("unit_price") or ""
                unit_price = Decimal(price_raw) if price_raw else product.selling_price
                so = create_sales_order(
                    customer=customer,
                    warehouse=warehouse,
                    items_data=[{"product": product, "quantity": qty, "unit_price": unit_price}],
                    notes=(request.POST.get("notes") or "").strip(),
                    actor_user=request.user,
                )
                messages.success(request, f"Sales Order {so.so_number} created.")
            elif action == "confirm_so":
                so = get_object_or_404(SalesOrder, id=request.POST.get("so_id"))
                confirm_sales_order(so=so, actor_user=request.user)
                messages.success(request, f"{so.so_number} confirmed; stock reserved.")
            elif action == "dispatch_all":
                so = get_object_or_404(SalesOrder, id=request.POST.get("so_id"))
                lines = [
                    {"so_item_id": it.id, "quantity": it.pending_dispatch_quantity}
                    for it in so.items.all()
                    if it.pending_dispatch_quantity > 0
                ]
                shp = create_shipment(so=so, shipment_lines=lines, actor_user=request.user)
                messages.success(request, f"Shipment {shp.shipment_number} dispatched; stock deducted.")
            elif action == "dispatch_partial":
                so = get_object_or_404(SalesOrder, id=request.POST.get("so_id"))
                so_item = so.items.first()
                qty = Decimal(request.POST.get("dispatch_quantity") or "0")
                shp = create_shipment(
                    so=so,
                    shipment_lines=[{"so_item_id": so_item.id, "quantity": qty}],
                    carrier=(request.POST.get("carrier") or "").strip(),
                    tracking_number=(request.POST.get("tracking_number") or "").strip(),
                    actor_user=request.user,
                )
                messages.success(request, f"Partial shipment {shp.shipment_number} dispatched ({qty} units).")
            elif action == "sales_return":
                so = get_object_or_404(SalesOrder, id=request.POST.get("so_id"))
                so_item = so.items.first()
                qty = Decimal(request.POST.get("return_quantity") or "0")
                restock = request.POST.get("restock") == "on"
                ret = process_sales_return(
                    so=so,
                    return_lines=[{"so_item_id": so_item.id, "quantity": qty, "restock": restock}],
                    reason=(request.POST.get("reason") or "").strip(),
                    actor_user=request.user,
                )
                messages.success(request, f"Return {ret.return_number} processed ({qty} units, restock={restock}).")
            elif action == "cancel_so":
                so = get_object_or_404(SalesOrder, id=request.POST.get("so_id"))
                cancel_sales_order(so=so, actor_user=request.user)
                messages.info(request, f"{so.so_number} cancelled; reserved stock released.")
            elif action == "generate_invoice":
                so = get_object_or_404(SalesOrder, id=request.POST.get("so_id"))
                inv = generate_invoice_from_sales_order(so=so, actor_user=request.user)
                messages.success(request, f"Invoice {inv.invoice_number} generated.")
        except (InventoryError, InvalidOperation, Exception) as exc:
            messages.error(request, str(exc))
        return redirect("sales-page")

    return render(
        request,
        "erp/sales.html",
        {
            "active_nav": "sales",
            "orders": SalesOrder.objects.select_related("customer", "warehouse").prefetch_related(
                "items", "items__product"
            )[:100],
            "customers": Customer.objects.filter(is_active=True),
            "warehouses": Warehouse.objects.filter(is_active=True),
            "products": Product.objects.filter(is_active=True),
        },
    )


@login_required
def invoices_page_view(request):
    if not _require_tenant(request):
        return redirect("login")

    if request.method == "POST" and request.POST.get("action") == "record_payment":
        try:
            inv = get_object_or_404(Invoice, id=request.POST.get("invoice_id"))
            amt = Decimal(request.POST.get("amount") or "0")
            record_invoice_payment(
                invoice=inv,
                amount=amt,
                reference=(request.POST.get("reference") or "").strip(),
                actor_user=request.user,
            )
            messages.success(request, f"Payment of {amt} recorded for {inv.invoice_number}.")
        except (InventoryError, InvalidOperation, Exception) as exc:
            messages.error(request, str(exc))
        return redirect("invoices-page")

    return render(
        request,
        "erp/invoices.html",
        {
            "active_nav": "invoices",
            "invoices": Invoice.objects.select_related("customer", "sales_order")[:100],
        },
    )


@login_required
def invoice_preview_view(request, invoice_id):
    if not _require_tenant(request):
        return redirect("login")
    invoice = get_object_or_404(
        Invoice.objects.select_related("customer").prefetch_related("items"), id=invoice_id
    )
    return render(request, "erp/invoice_preview.html", {"invoice": invoice})


@login_required
def invoice_pdf_view(request, invoice_id):
    if not _require_tenant(request):
        return redirect("login")
    invoice = get_object_or_404(
        Invoice.objects.select_related("customer").prefetch_related("items"), id=invoice_id
    )
    return invoice_pdf_response(invoice)
