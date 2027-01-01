"""Session-authenticated ERP web UI views for Products, Warehouses, Inventory, Transfers & Settings."""
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render

from apps.employees.models import CompanySettings, Employee
from apps.warehouses.models import StockTransfer, StockTransferItem, Warehouse

from .io_utils import bulk_import_products, export_products_csv, export_products_excel
from .models import Category, Product, StockBalance, StockMovement, UnitOfMeasure
from .services import (
    InventoryError,
    adjust_stock,
    dispatch_warehouse_transfer,
    get_inventory_valuation,
    get_low_stock_products,
    next_doc_number,
    receive_warehouse_transfer,
    reconcile_stock,
    record_opening_stock,
)


def _require_tenant(request):
    if getattr(request, "tenant_company", None) is None:
        return None
    return request.tenant_company


@login_required
def products_page_view(request):
    if not _require_tenant(request):
        return redirect("login")

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "create_product":
            try:
                name = (request.POST.get("name") or "").strip()
                sku = (request.POST.get("sku") or "").strip().upper()
                barcode = (request.POST.get("barcode") or "").strip() or None
                unit = get_object_or_404(UnitOfMeasure, id=request.POST.get("unit"))
                category_id = request.POST.get("category") or None
                category = Category.objects.filter(id=category_id).first() if category_id else None
                Product.objects.create(
                    name=name,
                    sku=sku,
                    barcode=barcode,
                    category=category,
                    unit=unit,
                    product_type=request.POST.get("product_type") or Product.ProductType.TRADING_GOOD,
                    purchase_price=Decimal(request.POST.get("purchase_price") or "0"),
                    selling_price=Decimal(request.POST.get("selling_price") or "0"),
                    tax_percentage=Decimal(request.POST.get("tax_percentage") or "0"),
                    min_stock_level=Decimal(request.POST.get("min_stock_level") or "0"),
                    max_stock_level=Decimal(request.POST.get("max_stock_level") or "0"),
                    description=(request.POST.get("description") or "").strip(),
                )
                messages.success(request, f"Product {sku} created.")
            except Exception as exc:
                messages.error(request, f"Could not create product: {exc}")
        elif action == "toggle_active":
            product = get_object_or_404(Product, id=request.POST.get("product_id"))
            product.is_active = not product.is_active
            product.save(update_fields=["is_active", "updated_at"])
            messages.info(request, f"{product.sku} marked {'active' if product.is_active else 'archived'}.")
        elif action == "create_category":
            cat_name = (request.POST.get("category_name") or "").strip()
            if cat_name:
                Category.objects.get_or_create(name=cat_name)
                messages.success(request, f"Category '{cat_name}' saved.")
        elif action == "bulk_import" and request.FILES.get("file"):
            res = bulk_import_products(request.FILES["file"])
            messages.success(
                request,
                f"Import finished: {res['created']} created, {res['updated']} updated, {len(res['errors'])} error(s).",
            )
        return redirect("products-page")

    q = (request.GET.get("q") or "").strip()
    cat_filter = request.GET.get("category") or ""
    export_fmt = request.GET.get("export") or ""

    qs = Product.objects.select_related("category", "unit").annotate(
        total_on_hand=Coalesce(Sum("stock_balances__quantity_on_hand"), Value(Decimal("0.0000"))),
        total_reserved=Coalesce(Sum("stock_balances__quantity_reserved"), Value(Decimal("0.0000"))),
    )
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(sku__icontains=q) | Q(barcode__icontains=q))
    if cat_filter:
        qs = qs.filter(category_id=cat_filter)

    if export_fmt == "csv":
        return export_products_csv(qs)
    if export_fmt == "xlsx":
        return export_products_excel(qs)

    return render(
        request,
        "erp/products.html",
        {
            "active_nav": "products",
            "products": qs[:200],
            "categories": Category.objects.filter(is_active=True),
            "units": UnitOfMeasure.objects.filter(is_active=True),
            "product_types": Product.ProductType.choices,
            "q": q,
            "cat_filter": cat_filter,
        },
    )


@login_required
def warehouses_page_view(request):
    if not _require_tenant(request):
        return redirect("login")

    if request.method == "POST":
        try:
            code = (request.POST.get("code") or "").strip().upper()
            name = (request.POST.get("name") or "").strip()
            manager_id = request.POST.get("manager") or None
            manager = Employee.objects.filter(id=manager_id).first() if manager_id else None
            Warehouse.objects.create(
                code=code,
                name=name,
                city=(request.POST.get("city") or "").strip(),
                state=(request.POST.get("state") or "").strip(),
                address=(request.POST.get("address") or "").strip(),
                phone=(request.POST.get("phone") or "").strip(),
                manager=manager,
            )
            messages.success(request, f"Warehouse {code} created.")
        except Exception as exc:
            messages.error(request, f"Could not create warehouse: {exc}")
        return redirect("warehouses-page")

    warehouses = Warehouse.objects.select_related("manager").annotate(
        assigned_count=Count("employee_assignments"),
        sku_count=Count("stock_balances", distinct=True),
        total_units=Coalesce(Sum("stock_balances__quantity_on_hand"), Value(Decimal("0.0000"))),
    )
    return render(
        request,
        "erp/warehouses.html",
        {
            "active_nav": "warehouses",
            "warehouses": warehouses,
            "employees": Employee.objects.filter(is_active=True),
        },
    )


@login_required
def inventory_page_view(request):
    if not _require_tenant(request):
        return redirect("login")

    if request.method == "POST":
        action = request.POST.get("action")
        try:
            product = get_object_or_404(Product, id=request.POST.get("product"))
            warehouse = get_object_or_404(Warehouse, id=request.POST.get("warehouse"))
            if action == "opening_stock":
                qty = Decimal(request.POST.get("quantity") or "0")
                cost_raw = request.POST.get("unit_cost") or ""
                unit_cost = Decimal(cost_raw) if cost_raw else None
                record_opening_stock(
                    product=product,
                    warehouse=warehouse,
                    quantity=qty,
                    unit_cost=unit_cost,
                    notes=(request.POST.get("notes") or "").strip(),
                    actor_user=request.user,
                )
                messages.success(request, f"Opening stock recorded for {product.sku}.")
            elif action == "adjust_stock":
                delta = Decimal(request.POST.get("quantity_delta") or "0")
                adjust_stock(
                    product=product,
                    warehouse=warehouse,
                    quantity_delta=delta,
                    reason=request.POST.get("reason") or "correction",
                    notes=(request.POST.get("notes") or "").strip(),
                    actor_user=request.user,
                )
                messages.success(request, f"Stock adjusted for {product.sku}.")
            elif action == "reconcile_stock":
                counted = Decimal(request.POST.get("counted_quantity") or "0")
                rec = reconcile_stock(
                    product=product,
                    warehouse=warehouse,
                    counted_quantity=counted,
                    notes=(request.POST.get("notes") or "").strip(),
                    actor_user=request.user,
                )
                messages.success(
                    request,
                    f"Reconciled {product.sku} (variance: {rec.variance_quantity}).",
                )
        except (InventoryError, InvalidOperation, Exception) as exc:
            messages.error(request, str(exc))
        return redirect("inventory-page")

    valuation = get_inventory_valuation()
    balances = StockBalance.objects.select_related("product", "product__unit", "warehouse").all()[:100]
    movements = StockMovement.objects.select_related("product", "warehouse").all()[:50]
    low_stock = get_low_stock_products()[:20]

    return render(
        request,
        "erp/inventory.html",
        {
            "active_nav": "inventory",
            "valuation": valuation,
            "balances": balances,
            "movements": movements,
            "low_stock": low_stock,
            "products": Product.objects.filter(is_active=True),
            "warehouses": Warehouse.objects.filter(is_active=True),
        },
    )


@login_required
def transfers_page_view(request):
    if not _require_tenant(request):
        return redirect("login")

    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "create_transfer":
                src = get_object_or_404(Warehouse, id=request.POST.get("source_warehouse"))
                dst = get_object_or_404(Warehouse, id=request.POST.get("destination_warehouse"))
                if src.id == dst.id:
                    raise InventoryError("Source and destination warehouses must be different.")
                product = get_object_or_404(Product, id=request.POST.get("product"))
                qty = Decimal(request.POST.get("quantity") or "0")
                if qty <= 0:
                    raise InventoryError("Transfer quantity must be greater than zero.")
                trf = StockTransfer.objects.create(
                    transfer_number=next_doc_number("TRF"),
                    source_warehouse=src,
                    destination_warehouse=dst,
                    notes=(request.POST.get("notes") or "").strip(),
                    created_by_user_id=request.user.id,
                    created_by_email=request.user.email,
                )
                StockTransferItem.objects.create(
                    transfer=trf, product=product, requested_quantity=qty
                )
                messages.success(request, f"Transfer {trf.transfer_number} drafted.")
            elif action == "dispatch":
                trf = get_object_or_404(StockTransfer, id=request.POST.get("transfer_id"))
                dispatch_warehouse_transfer(transfer=trf, actor_user=request.user)
                messages.success(request, f"Transfer {trf.transfer_number} dispatched (in transit).")
            elif action == "receive_all":
                trf = get_object_or_404(StockTransfer, id=request.POST.get("transfer_id"))
                receipts = {
                    str(it.product_id): it.in_transit_quantity
                    for it in trf.items.all()
                    if it.in_transit_quantity > 0
                }
                receive_warehouse_transfer(transfer=trf, receipts=receipts, actor_user=request.user)
                messages.success(request, f"Transfer {trf.transfer_number} received.")
            elif action == "cancel_transfer":
                trf = get_object_or_404(StockTransfer, id=request.POST.get("transfer_id"))
                if trf.status != StockTransfer.Status.DRAFT:
                    raise InventoryError("Only draft transfers can be cancelled.")
                trf.status = StockTransfer.Status.CANCELLED
                trf.save(update_fields=["status", "updated_at"])
                messages.info(request, f"Transfer {trf.transfer_number} cancelled.")
        except (InventoryError, InvalidOperation, Exception) as exc:
            messages.error(request, str(exc))
        return redirect("transfers-page")

    transfers = StockTransfer.objects.select_related(
        "source_warehouse", "destination_warehouse"
    ).prefetch_related("items", "items__product")[:50]
    return render(
        request,
        "erp/transfers.html",
        {
            "active_nav": "transfers",
            "transfers": transfers,
            "warehouses": Warehouse.objects.filter(is_active=True),
            "products": Product.objects.filter(is_active=True),
        },
    )


@login_required
def company_settings_page_view(request):
    if not _require_tenant(request):
        return redirect("login")

    settings_obj = CompanySettings.objects.first()
    if request.method == "POST" and settings_obj:
        settings_obj.company_name = (request.POST.get("company_name") or settings_obj.company_name).strip()
        settings_obj.legal_name = (request.POST.get("legal_name") or "").strip()
        settings_obj.email = (request.POST.get("email") or "").strip()
        settings_obj.phone = (request.POST.get("phone") or "").strip()
        settings_obj.address = (request.POST.get("address") or "").strip()
        settings_obj.tax_registration = (request.POST.get("tax_registration") or "").strip()
        settings_obj.currency = (request.POST.get("currency") or "INR").strip().upper()
        settings_obj.timezone = (request.POST.get("timezone") or "Asia/Kolkata").strip()
        settings_obj.invoice_prefix = (request.POST.get("invoice_prefix") or "INV-").strip()
        settings_obj.allow_negative_stock = request.POST.get("allow_negative_stock") == "on"
        try:
            settings_obj.default_tax_rate = Decimal(request.POST.get("default_tax_rate") or "0")
        except InvalidOperation:
            pass
        settings_obj.save()
        messages.success(request, "Company settings updated.")
        return redirect("settings-page")

    return render(
        request,
        "erp/settings.html",
        {"active_nav": "settings", "settings_obj": settings_obj},
    )
