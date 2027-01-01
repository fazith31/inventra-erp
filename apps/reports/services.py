"""Deterministic report builders exporting to CSV, Excel (.xlsx), or PDF."""
import csv
import io
from xml.sax.saxutils import escape

from django.http import HttpResponse
from openpyxl import Workbook
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from apps.analytics.services import get_full_analytics_dashboard, get_supplier_performance
from apps.customers.models import Customer
from apps.inventory.io_utils import _safe_cell
from apps.inventory.models import StockBalance, StockMovement
from apps.manufacturing.models import ProductionOrder
from apps.purchases.models import PurchaseOrder
from apps.sales.models import Invoice, SalesOrder
from apps.warehouses.models import Warehouse


def build_report_dataset(report_type: str, filters: dict | None = None) -> tuple[str, list[str], list[list]]:
    filters = filters or {}
    start_date = filters.get("start_date") or None
    end_date = filters.get("end_date") or None

    if report_type == "inventory":
        qs = StockBalance.objects.select_related("product", "warehouse")
        rows = [
            [
                b.product.sku,
                b.product.name,
                b.warehouse.code,
                str(b.quantity_on_hand),
                str(b.quantity_reserved),
                str(b.quantity_in_transit),
                str(b.average_unit_cost),
                str(b.inventory_value),
            ]
            for b in qs
        ]
        return "Inventory Valuation Report", ["SKU", "Product", "Warehouse", "On Hand", "Reserved", "In Transit", "Avg Cost", "Value"], rows

    if report_type == "stock_movements":
        qs = StockMovement.objects.select_related("product", "warehouse")
        if start_date:
            qs = qs.filter(created_at__date__gte=start_date)
        if end_date:
            qs = qs.filter(created_at__date__lte=end_date)
        rows = [
            [m.movement_number, m.movement_type, m.product.sku, m.warehouse.code, str(m.quantity_delta), str(m.balance_after), m.reference_number, m.created_at.strftime("%Y-%m-%d %H:%M")]
            for m in qs[:5000]
        ]
        return "Stock Movement Ledger", ["Ledger #", "Type", "SKU", "Warehouse", "Delta", "Balance After", "Reference", "Date"], rows

    if report_type == "warehouse":
        rows = [
            [w.code, w.name, w.city, w.state, "Active" if w.is_active else "Inactive"]
            for w in Warehouse.objects.all()
        ]
        return "Warehouse Report", ["Code", "Name", "City", "State", "Status"], rows

    if report_type == "purchases":
        qs = PurchaseOrder.objects.select_related("supplier", "warehouse")
        if start_date:
            qs = qs.filter(order_date__gte=start_date)
        if end_date:
            qs = qs.filter(order_date__lte=end_date)
        rows = [
            [p.po_number, p.supplier.name, p.warehouse.code, str(p.order_date), p.status, str(p.grand_total)]
            for p in qs
        ]
        return "Purchase Orders Report", ["PO #", "Supplier", "Warehouse", "Order Date", "Status", "Grand Total"], rows

    if report_type == "suppliers":
        data = get_supplier_performance()
        rows = [
            [d["supplier"], str(d["accepted_qty"]), str(d["damaged_qty"]), str(d["spend"]), f"{d['acceptance_rate_pct']}%"]
            for d in data
        ]
        return "Supplier Performance Report", ["Supplier", "Accepted Qty", "Damaged Qty", "Total Spend", "Acceptance %"], rows

    if report_type == "sales":
        qs = SalesOrder.objects.select_related("customer", "warehouse")
        if start_date:
            qs = qs.filter(order_date__gte=start_date)
        if end_date:
            qs = qs.filter(order_date__lte=end_date)
        rows = [
            [s.so_number, s.customer.name, s.warehouse.code, str(s.order_date), s.status, str(s.grand_total)]
            for s in qs
        ]
        return "Sales Orders Report", ["SO #", "Customer", "Warehouse", "Order Date", "Status", "Grand Total"], rows

    if report_type == "customers":
        rows = [
            [c.code, c.name, c.email, c.phone, c.payment_terms, str(c.outstanding_balance)]
            for c in Customer.objects.all()
        ]
        return "Customer Report", ["Code", "Name", "Email", "Phone", "Terms", "Outstanding"], rows

    if report_type == "invoices":
        qs = Invoice.objects.select_related("customer")
        if start_date:
            qs = qs.filter(invoice_date__gte=start_date)
        if end_date:
            qs = qs.filter(invoice_date__lte=end_date)
        rows = [
            [i.invoice_number, i.customer.name, str(i.invoice_date), str(i.grand_total), str(i.amount_paid), str(i.balance_due), i.payment_status]
            for i in qs
        ]
        return "Invoices Report", ["Invoice #", "Customer", "Date", "Total", "Paid", "Due", "Status"], rows

    if report_type == "manufacturing":
        qs = ProductionOrder.objects.select_related("finished_product", "bom")
        rows = [
            [o.order_number, o.finished_product.sku, o.bom.code, str(o.planned_quantity), str(o.produced_quantity), str(o.wastage_quantity), f"{o.yield_percentage}%", str(o.total_cost), o.status]
            for o in qs
        ]
        return "Manufacturing Report", ["Order #", "Finished SKU", "BOM", "Planned", "Produced", "Wastage", "Yield %", "Total Cost", "Status"], rows

    # Default / business_performance
    dash = get_full_analytics_dashboard(start_date=start_date, end_date=end_date)
    k = dash["kpis"]
    rows = [[metric.replace("_", " ").title(), str(val)] for metric, val in k.items()]
    return "Business Performance Summary", ["Metric", "Value"], rows


def render_report_bytes(title: str, headers: list[str], rows: list[list], fmt: str) -> tuple[bytes, str, str]:
    if fmt == "csv":
        sio = io.StringIO()
        writer = csv.writer(sio)
        writer.writerow(headers)
        for row in rows:
            writer.writerow([_safe_cell(str(v)) for v in row])
        return sio.getvalue().encode("utf-8"), "text/csv; charset=utf-8", "csv"

    if fmt == "xlsx":
        wb = Workbook()
        ws = wb.active
        ws.title = title[:31]
        ws.append(headers)
        for row in rows:
            ws.append([_safe_cell(v) for v in row])
        bio = io.BytesIO()
        wb.save(bio)
        return (
            bio.getvalue(),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "xlsx",
        )

    # PDF
    bio = io.BytesIO()
    doc = SimpleDocTemplate(bio, pagesize=landscape(A4))
    styles = getSampleStyleSheet()
    elements = [Paragraph(escape(title), styles["Heading1"]), Spacer(1, 12)]
    table_data = [[escape(str(h)) for h in headers]] + [[str(c) for c in r] for r in rows[:500]]
    tbl = Table(table_data, repeatRows=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#cbd5e1")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
            ]
        )
    )
    elements.append(tbl)
    doc.build(elements)
    return bio.getvalue(), "application/pdf", "pdf"


def stream_report_response(report_type: str, export_format: str, filters: dict | None = None) -> HttpResponse:
    title, headers, rows = build_report_dataset(report_type, filters)
    content, mime, ext = render_report_bytes(title, headers, rows, export_format)
    resp = HttpResponse(content, content_type=mime)
    resp["Content-Disposition"] = f'attachment; filename="{report_type}_report.{ext}"'
    return resp
