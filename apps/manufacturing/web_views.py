"""Session-authenticated web UI views for Manufacturing, Analytics & Reports."""
import json  # noqa: F401
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from apps.analytics.services import get_full_analytics_dashboard
from apps.inventory.models import Category, Product
from apps.inventory.services import InventoryError
from apps.reports.models import ReportJob
from apps.reports.services import stream_report_response
from apps.warehouses.models import Warehouse

from .models import BillOfMaterials, ProductionOrder
from .services import (
    clone_bom_new_version,
    create_bom,
    create_production_order,
    issue_raw_materials,
    record_production_output,
)


def _require_tenant(request):
    return getattr(request, "tenant_company", None)


@login_required
def manufacturing_page_view(request):
    if not _require_tenant(request):
        return redirect("login")

    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "create_bom":
                fg = get_object_or_404(Product, id=request.POST.get("finished_product"))
                rm = get_object_or_404(Product, id=request.POST.get("raw_material"))
                qty = Decimal(request.POST.get("quantity_per_batch") or "1")
                bom = create_bom(
                    finished_product=fg,
                    name=(request.POST.get("name") or f"{fg.name} BOM").strip(),
                    items_data=[
                        {
                            "raw_material": rm,
                            "quantity_per_batch": qty,
                            "wastage_percentage": Decimal(request.POST.get("wastage_pct") or "0"),
                        }
                    ],
                    output_quantity=Decimal(request.POST.get("output_quantity") or "1"),
                    labor_cost_per_batch=Decimal(request.POST.get("labor_cost") or "0"),
                    overhead_cost_per_batch=Decimal(request.POST.get("overhead_cost") or "0"),
                    actor_user=request.user,
                )
                messages.success(request, f"BOM {bom.code} created.")
            elif action == "clone_bom":
                bom = get_object_or_404(BillOfMaterials, id=request.POST.get("bom_id"))
                new_bom = clone_bom_new_version(bom=bom, actor_user=request.user)
                messages.success(request, f"Created BOM version {new_bom.code}.")
            elif action == "create_order":
                bom = get_object_or_404(BillOfMaterials, id=request.POST.get("bom"))
                rm_wh = get_object_or_404(Warehouse, id=request.POST.get("raw_material_warehouse"))
                fg_wh = get_object_or_404(Warehouse, id=request.POST.get("finished_goods_warehouse"))
                order = create_production_order(
                    bom=bom,
                    raw_material_warehouse=rm_wh,
                    finished_goods_warehouse=fg_wh,
                    planned_quantity=Decimal(request.POST.get("planned_quantity") or "1"),
                    actor_user=request.user,
                )
                messages.success(request, f"Production Order {order.order_number} planned.")
            elif action == "issue_materials":
                order = get_object_or_404(ProductionOrder, id=request.POST.get("order_id"))
                issue_raw_materials(order=order, actor_user=request.user)
                messages.success(request, f"Raw materials issued for {order.order_number}.")
            elif action == "record_output":
                order = get_object_or_404(ProductionOrder, id=request.POST.get("order_id"))
                good = Decimal(request.POST.get("good_quantity") or "0")
                waste = Decimal(request.POST.get("wastage_quantity") or "0")
                record_production_output(
                    order=order, good_quantity=good, wastage_quantity=waste, actor_user=request.user
                )
                messages.success(request, f"Output recorded for {order.order_number}.")
        except (InventoryError, InvalidOperation, Exception) as exc:
            messages.error(request, str(exc))
        return redirect("manufacturing-page")

    return render(
        request,
        "erp/manufacturing.html",
        {
            "active_nav": "manufacturing",
            "boms": BillOfMaterials.objects.select_related("finished_product").prefetch_related(
                "items", "items__raw_material"
            ),
            "orders": ProductionOrder.objects.select_related("finished_product", "bom")[:50],
            "products": Product.objects.filter(is_active=True),
            "warehouses": Warehouse.objects.filter(is_active=True),
        },
    )


@login_required
def analytics_page_view(request):
    if not _require_tenant(request):
        return redirect("login")

    from datetime import date

    raw_start = request.GET.get("start_date") or None
    raw_end = request.GET.get("end_date") or None
    try:
        start_date = date.fromisoformat(raw_start) if raw_start else None
    except ValueError:
        start_date = None
        messages.warning(request, "Ignored invalid start date (use YYYY-MM-DD).")
    try:
        end_date = date.fromisoformat(raw_end) if raw_end else None
    except ValueError:
        end_date = None
        messages.warning(request, "Ignored invalid end date (use YYYY-MM-DD).")
    warehouse_id = request.GET.get("warehouse") or None
    category_id = request.GET.get("category") or None

    dashboard = get_full_analytics_dashboard(
        start_date=start_date,
        end_date=end_date,
        warehouse_id=warehouse_id,
        category_id=category_id,
    )
    return render(
        request,
        "erp/analytics.html",
        {
            "active_nav": "analytics",
            "dashboard": dashboard,
            "chart_data_json": json.dumps(dashboard),
            "warehouses": Warehouse.objects.filter(is_active=True),
            "categories": Category.objects.filter(is_active=True),
            "filters": {
                "start_date": start_date or "",
                "end_date": end_date or "",
                "warehouse": warehouse_id or "",
                "category": category_id or "",
            },
        },
    )


@login_required
def reports_page_view(request):
    if not _require_tenant(request):
        return redirect("login")

    export_type = request.GET.get("export")
    if export_type:
        fmt = (request.GET.get("format") or "csv").lower()
        filters = {
            "start_date": request.GET.get("start_date") or "",
            "end_date": request.GET.get("end_date") or "",
        }
        ReportJob.objects.create(
            report_type=export_type,
            export_format=fmt,
            filters=filters,
            status=ReportJob.Status.COMPLETED,
            requested_by_user_id=request.user.id,
            requested_by_email=request.user.email,
        )
        return stream_report_response(export_type, fmt, filters)

    return render(
        request,
        "erp/reports.html",
        {
            "active_nav": "reports",
            "report_types": ReportJob.ReportType.choices,
            "recent_jobs": ReportJob.objects.all()[:20],
        },
    )
