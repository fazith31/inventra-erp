"""CSV and Excel (.xlsx) import/export helpers with formula-injection protection."""
import csv
import io
import zipfile
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError
from django.http import HttpResponse
from openpyxl import Workbook, load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from apps.tenants.context import tenant_atomic

from .models import Category, Product, UnitOfMeasure

EXPORT_HEADERS = [
    "name",
    "sku",
    "barcode",
    "category",
    "unit",
    "product_type",
    "purchase_price",
    "selling_price",
    "tax_percentage",
    "min_stock_level",
    "max_stock_level",
    "description",
    "is_active",
]


def _safe_cell(value):
    """Neutralize spreadsheet formula injection when exporting user-controlled strings."""
    if isinstance(value, str) and value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def export_products_csv(queryset) -> HttpResponse:
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="products_export.csv"'
    writer = csv.writer(response)
    writer.writerow(EXPORT_HEADERS)
    for p in queryset.select_related("category", "unit"):
        writer.writerow(
            [
                _safe_cell(p.name),
                _safe_cell(p.sku),
                _safe_cell(p.barcode or ""),
                _safe_cell(p.category.name if p.category else ""),
                _safe_cell(p.unit.abbreviation if p.unit else ""),
                p.product_type,
                str(p.purchase_price),
                str(p.selling_price),
                str(p.tax_percentage),
                str(p.min_stock_level),
                str(p.max_stock_level),
                _safe_cell(p.description),
                "true" if p.is_active else "false",
            ]
        )
    return response


def export_products_excel(queryset) -> HttpResponse:
    wb = Workbook()
    ws = wb.active
    ws.title = "Products"
    ws.append(EXPORT_HEADERS)
    for p in queryset.select_related("category", "unit"):
        ws.append(
            [
                _safe_cell(p.name),
                _safe_cell(p.sku),
                _safe_cell(p.barcode or ""),
                _safe_cell(p.category.name if p.category else ""),
                _safe_cell(p.unit.abbreviation if p.unit else ""),
                p.product_type,
                float(p.purchase_price),
                float(p.selling_price),
                float(p.tax_percentage),
                float(p.min_stock_level),
                float(p.max_stock_level),
                _safe_cell(p.description),
                "true" if p.is_active else "false",
            ]
        )
    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    response = HttpResponse(
        buffer.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = 'attachment; filename="products_export.xlsx"'
    return response


def _parse_decimal(raw, default="0"):
    val = str(raw).strip() if raw not in (None, "") else default
    try:
        dec = Decimal(val)
        if dec < 0:
            raise ValueError("Must be non-negative")
        return dec
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid decimal value: {raw!r}") from exc


def bulk_import_products(uploaded_file) -> dict:
    """Import products from CSV or XLSX inside a single atomic savepoint validation pass."""
    filename = (uploaded_file.name or "").lower()
    rows = []

    if uploaded_file.size > 10 * 1024 * 1024:
        return {"created": 0, "updated": 0, "errors": [{"row": 0, "error": "File exceeds 10 MB limit."}]}

    if filename.endswith(".csv"):
        try:
            raw_text = uploaded_file.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            return {
                "created": 0,
                "updated": 0,
                "errors": [{"row": 0, "error": "CSV file must be valid UTF-8 encoded text."}],
            }
        reader = csv.DictReader(io.StringIO(raw_text))
        rows = list(reader)
    elif filename.endswith(".xlsx"):
        try:
            wb = load_workbook(uploaded_file, read_only=True, data_only=True)
            ws = wb.active
            header_row = None
            for idx, values in enumerate(ws.iter_rows(values_only=True)):
                if idx == 0:
                    header_row = [str(c or "").strip().lower() for c in values]
                    continue
                if not any(values):
                    continue
                rows.append(dict(zip(header_row, values)))
        except (zipfile.BadZipFile, InvalidFileException, OSError, ValueError, KeyError):
            return {
                "created": 0,
                "updated": 0,
                "errors": [{"row": 0, "error": "Invalid or corrupted Excel (.xlsx) file."}],
            }
    else:
        return {"created": 0, "updated": 0, "errors": [{"row": 0, "error": "Only .csv and .xlsx files are supported."}]}

    errors = []
    created = 0
    updated = 0
    valid_types = {choice[0] for choice in Product.ProductType.choices}

    with tenant_atomic():
        default_unit = UnitOfMeasure.objects.filter(abbreviation="pcs").first()
        for idx, row in enumerate(rows, start=2):
            norm = {str(k or "").strip().lower(): v for k, v in row.items()}
            sku = str(norm.get("sku") or "").strip().upper()
            name = str(norm.get("name") or "").strip()
            if not sku or not name:
                errors.append({"row": idx, "error": "Missing required 'sku' or 'name'."})
                continue

            try:
                purchase_price = _parse_decimal(norm.get("purchase_price"))
                selling_price = _parse_decimal(norm.get("selling_price"))
                tax_percentage = _parse_decimal(norm.get("tax_percentage"))
                min_stock = _parse_decimal(norm.get("min_stock_level"))
                max_stock = _parse_decimal(norm.get("max_stock_level"))
            except ValueError as exc:
                errors.append({"row": idx, "sku": sku, "error": str(exc)})
                continue

            cat_name = str(norm.get("category") or "").strip()
            category = None
            if cat_name:
                category, _ = Category.objects.get_or_create(name=cat_name)

            unit_abbr = str(norm.get("unit") or "").strip().lower()
            unit = None
            if unit_abbr:
                unit = UnitOfMeasure.objects.filter(abbreviation__iexact=unit_abbr).first()
                if unit is None:
                    unit, _ = UnitOfMeasure.objects.get_or_create(
                        abbreviation=unit_abbr[:16],
                        defaults={"name": unit_abbr.title()},
                    )
            else:
                unit = default_unit or UnitOfMeasure.objects.first()

            product_type = str(norm.get("product_type") or Product.ProductType.TRADING_GOOD).strip().lower()
            if product_type not in valid_types:
                product_type = Product.ProductType.TRADING_GOOD

            barcode_raw = str(norm.get("barcode") or "").strip() or None
            is_active_raw = str(norm.get("is_active") if norm.get("is_active") is not None else "true").strip().lower()
            is_active = is_active_raw not in ("false", "0", "no", "inactive")

            try:
                with tenant_atomic():
                    _obj, was_created = Product.objects.update_or_create(
                        sku=sku,
                        defaults={
                            "name": name,
                            "barcode": barcode_raw,
                            "category": category,
                            "unit": unit,
                            "product_type": product_type,
                            "purchase_price": purchase_price,
                            "selling_price": selling_price,
                            "tax_percentage": tax_percentage,
                            "min_stock_level": min_stock,
                            "max_stock_level": max_stock,
                            "description": str(norm.get("description") or "").strip(),
                            "is_active": is_active,
                        },
                    )
            except IntegrityError:
                errors.append({"row": idx, "sku": sku, "error": "Duplicate barcode or constraint violation."})
                continue

            if was_created:
                created += 1
            else:
                updated += 1

    return {"created": created, "updated": updated, "errors": errors}
