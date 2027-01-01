"""Pure Pandas & NumPy business analytics computed from live tenant ERP data.

No machine learning or deep learning is used — strictly deterministic statistical
aggregations, moving averages, growth rates, margins, and performance KPIs.
"""
import numpy as np
import pandas as pd

from apps.customers.models import Customer
from apps.inventory.models import StockBalance, StockMovement
from apps.manufacturing.models import ProductionOrder
from apps.purchases.models import GoodsReceiptItem, PurchaseOrder
from apps.sales.models import Invoice, SalesOrder, SalesOrderItem
from apps.suppliers.models import Supplier


def _to_df(rows: list[dict], columns: list[str]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=columns)
    return pd.DataFrame(rows)


def _safe_float(val) -> float:
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return 0.0
    return round(float(val), 2)


def _filter_date_range(qs, field: str, start_date=None, end_date=None):
    if start_date:
        qs = qs.filter(**{f"{field}__gte": start_date})
    if end_date:
        qs = qs.filter(**{f"{field}__lte": end_date})
    return qs


def build_sales_dataframe(*, start_date=None, end_date=None, warehouse_id=None) -> pd.DataFrame:
    qs = SalesOrder.objects.exclude(status=SalesOrder.Status.CANCELLED)
    qs = _filter_date_range(qs, "order_date", start_date, end_date)
    if warehouse_id:
        qs = qs.filter(warehouse_id=warehouse_id)
    rows = list(qs.values("order_date", "grand_total", "subtotal", "tax_total", "discount_total", "customer__name", "status"))
    df = _to_df(
        rows,
        ["order_date", "grand_total", "subtotal", "tax_total", "discount_total", "customer__name", "status"],
    )
    if not df.empty:
        df["order_date"] = pd.to_datetime(df["order_date"])
        for col in ("grand_total", "subtotal", "tax_total", "discount_total"):
            df[col] = df[col].astype(float)
    return df


def get_sales_analytics(
    *, start_date=None, end_date=None, warehouse_id=None
) -> dict:
    df = build_sales_dataframe(start_date=start_date, end_date=end_date, warehouse_id=warehouse_id)
    if df.empty:
        return {
            "total_revenue": 0.0,
            "order_count": 0,
            "average_order_value": 0.0,
            "daily": [],
            "monthly": [],
            "annual": [],
            "revenue_trend_growth_pct": 0.0,
        }

    total_rev = float(np.sum(df["grand_total"].to_numpy()))
    avg_order = float(np.mean(df["grand_total"].to_numpy()))

    daily_grp = (
        df.assign(day=df["order_date"].dt.strftime("%Y-%m-%d"))
        .groupby("day", as_index=False)["grand_total"]
        .sum()
        .sort_values("day")
    )
    daily_grp["moving_avg_7d"] = daily_grp["grand_total"].rolling(window=7, min_periods=1).mean()

    monthly_grp = (
        df.assign(month=df["order_date"].dt.strftime("%Y-%m"))
        .groupby("month", as_index=False)["grand_total"]
        .sum()
        .sort_values("month")
    )
    growth_pct = 0.0
    if len(monthly_grp) >= 2:
        prev_val = float(monthly_grp["grand_total"].iloc[-2])
        curr_val = float(monthly_grp["grand_total"].iloc[-1])
        if prev_val > 0:
            growth_pct = round(((curr_val - prev_val) / prev_val) * 100.0, 2)

    annual_grp = (
        df.assign(year=df["order_date"].dt.strftime("%Y"))
        .groupby("year", as_index=False)["grand_total"]
        .sum()
        .sort_values("year")
    )

    return {
        "total_revenue": round(total_rev, 2),
        "order_count": int(len(df)),
        "average_order_value": round(avg_order, 2),
        "revenue_trend_growth_pct": growth_pct,
        "daily": [
            {
                "label": r["day"],
                "value": round(float(r["grand_total"]), 2),
                "moving_avg": round(float(r["moving_avg_7d"]), 2),
            }
            for _, r in daily_grp.iterrows()
        ],
        "monthly": [
            {"label": r["month"], "value": round(float(r["grand_total"]), 2)}
            for _, r in monthly_grp.iterrows()
        ],
        "annual": [
            {"label": r["year"], "value": round(float(r["grand_total"]), 2)}
            for _, r in annual_grp.iterrows()
        ],
    }


def get_purchase_analytics(*, start_date=None, end_date=None, warehouse_id=None) -> dict:
    qs = PurchaseOrder.objects.exclude(
        status__in=[PurchaseOrder.Status.CANCELLED, PurchaseOrder.Status.REJECTED]
    )
    qs = _filter_date_range(qs, "order_date", start_date, end_date)
    if warehouse_id:
        qs = qs.filter(warehouse_id=warehouse_id)
    rows = list(qs.values("order_date", "grand_total", "supplier__name", "status"))
    df = _to_df(rows, ["order_date", "grand_total", "supplier__name", "status"])
    if df.empty:
        return {"total_spend": 0.0, "order_count": 0, "monthly": [], "by_supplier": []}

    df["order_date"] = pd.to_datetime(df["order_date"])
    df["grand_total"] = df["grand_total"].astype(float)
    monthly = (
        df.assign(month=df["order_date"].dt.strftime("%Y-%m"))
        .groupby("month", as_index=False)["grand_total"]
        .sum()
        .sort_values("month")
    )
    by_sup = (
        df.groupby("supplier__name", as_index=False)["grand_total"]
        .sum()
        .sort_values("grand_total", ascending=False)
        .head(10)
    )
    return {
        "total_spend": round(float(np.sum(df["grand_total"].to_numpy())), 2),
        "order_count": int(len(df)),
        "monthly": [{"label": r["month"], "value": round(float(r["grand_total"]), 2)} for _, r in monthly.iterrows()],
        "by_supplier": [{"label": r["supplier__name"], "value": round(float(r["grand_total"]), 2)} for _, r in by_sup.iterrows()],
    }


def get_inventory_analytics(*, warehouse_id=None, category_id=None) -> dict:
    qs = StockBalance.objects.select_related("product", "product__category", "warehouse")
    if warehouse_id:
        qs = qs.filter(warehouse_id=warehouse_id)
    if category_id:
        qs = qs.filter(product__category_id=category_id)
    rows = list(
        qs.values(
            "product__sku",
            "product__name",
            "product__category__name",
            "warehouse__code",
            "quantity_on_hand",
            "quantity_reserved",
            "average_unit_cost",
        )
    )
    df = _to_df(
        rows,
        [
            "product__sku",
            "product__name",
            "product__category__name",
            "warehouse__code",
            "quantity_on_hand",
            "quantity_reserved",
            "average_unit_cost",
        ],
    )
    if df.empty:
        return {"total_value": 0.0, "total_units": 0.0, "by_warehouse": [], "by_category": []}

    df["qty"] = df["quantity_on_hand"].astype(float)
    df["cost"] = df["average_unit_cost"].astype(float)
    df["value"] = df["qty"] * df["cost"]
    df["product__category__name"] = df["product__category__name"].fillna("Uncategorized")

    by_wh = df.groupby("warehouse__code", as_index=False)["value"].sum().sort_values("value", ascending=False)
    by_cat = df.groupby("product__category__name", as_index=False)["value"].sum().sort_values("value", ascending=False)

    return {
        "total_value": round(float(np.sum(df["value"].to_numpy())), 2),
        "total_units": round(float(np.sum(df["qty"].to_numpy())), 2),
        "by_warehouse": [{"label": r["warehouse__code"], "value": round(float(r["value"]), 2)} for _, r in by_wh.iterrows()],
        "by_category": [{"label": r["product__category__name"], "value": round(float(r["value"]), 2)} for _, r in by_cat.iterrows()],
    }


def get_stock_movement_analytics(*, start_date=None, end_date=None, warehouse_id=None) -> dict:
    qs = StockMovement.objects.all()
    if start_date:
        qs = qs.filter(created_at__date__gte=start_date)
    if end_date:
        qs = qs.filter(created_at__date__lte=end_date)
    if warehouse_id:
        qs = qs.filter(warehouse_id=warehouse_id)
    rows = list(qs.values("movement_type", "quantity_delta"))
    df = _to_df(rows, ["movement_type", "quantity_delta"])
    if df.empty:
        return {"total_movements": 0, "by_type": []}
    df["abs_qty"] = df["quantity_delta"].astype(float).abs()
    grp = df.groupby("movement_type", as_index=False)["abs_qty"].sum().sort_values("abs_qty", ascending=False)
    return {
        "total_movements": int(len(df)),
        "by_type": [{"label": r["movement_type"], "value": round(float(r["abs_qty"]), 2)} for _, r in grp.iterrows()],
    }


def get_product_performance(*, start_date=None, end_date=None, category_id=None, product_id=None) -> list[dict]:
    qs = SalesOrderItem.objects.exclude(sales_order__status=SalesOrder.Status.CANCELLED)
    if start_date:
        qs = qs.filter(sales_order__order_date__gte=start_date)
    if end_date:
        qs = qs.filter(sales_order__order_date__lte=end_date)
    if category_id:
        qs = qs.filter(product__category_id=category_id)
    if product_id:
        qs = qs.filter(product_id=product_id)
    rows = list(qs.values("product__sku", "product__name", "quantity", "line_total"))
    df = _to_df(rows, ["product__sku", "product__name", "quantity", "line_total"])
    if df.empty:
        return []
    df["quantity"] = df["quantity"].astype(float)
    df["line_total"] = df["line_total"].astype(float)
    grp = (
        df.groupby(["product__sku", "product__name"], as_index=False)[["quantity", "line_total"]]
        .sum()
        .sort_values("line_total", ascending=False)
        .head(15)
    )
    return [
        {
            "sku": r["product__sku"],
            "name": r["product__name"],
            "units_sold": round(float(r["quantity"]), 2),
            "revenue": round(float(r["line_total"]), 2),
        }
        for _, r in grp.iterrows()
    ]


def get_customer_performance(*, start_date=None, end_date=None) -> list[dict]:
    qs = Invoice.objects.exclude(payment_status=Invoice.PaymentStatus.CANCELLED)
    qs = _filter_date_range(qs, "invoice_date", start_date, end_date)
    rows = list(qs.values("customer__code", "customer__name", "grand_total", "amount_paid"))
    df = _to_df(rows, ["customer__code", "customer__name", "grand_total", "amount_paid"])
    if df.empty:
        return []
    df["grand_total"] = df["grand_total"].astype(float)
    df["amount_paid"] = df["amount_paid"].astype(float)
    grp = (
        df.groupby(["customer__code", "customer__name"], as_index=False)[["grand_total", "amount_paid"]]
        .sum()
        .sort_values("grand_total", ascending=False)
        .head(15)
    )
    return [
        {
            "code": r["customer__code"],
            "name": r["customer__name"],
            "billed": round(float(r["grand_total"]), 2),
            "collected": round(float(r["amount_paid"]), 2),
            "balance": round(float(r["grand_total"] - r["amount_paid"]), 2),
        }
        for _, r in grp.iterrows()
    ]


def get_supplier_performance() -> list[dict]:
    rows = list(
        GoodsReceiptItem.objects.values(
            "goods_receipt__purchase_order__supplier__name",
            "accepted_quantity",
            "damaged_quantity",
            "rejected_quantity",
            "line_value",
        )
    )
    df = _to_df(
        rows,
        [
            "goods_receipt__purchase_order__supplier__name",
            "accepted_quantity",
            "damaged_quantity",
            "rejected_quantity",
            "line_value",
        ],
    )
    if df.empty:
        return []
    for col in ("accepted_quantity", "damaged_quantity", "rejected_quantity", "line_value"):
        df[col] = df[col].astype(float)
    grp = df.groupby("goods_receipt__purchase_order__supplier__name", as_index=False).sum()
    results = []
    for _, r in grp.iterrows():
        total_insp = r["accepted_quantity"] + r["damaged_quantity"] + r["rejected_quantity"]
        rate = (r["accepted_quantity"] / total_insp * 100.0) if total_insp > 0 else 0.0
        results.append(
            {
                "supplier": r["goods_receipt__purchase_order__supplier__name"],
                "accepted_qty": round(float(r["accepted_quantity"]), 2),
                "damaged_qty": round(float(r["damaged_quantity"]), 2),
                "spend": round(float(r["line_value"]), 2),
                "acceptance_rate_pct": round(rate, 2),
            }
        )
    return sorted(results, key=lambda x: x["spend"], reverse=True)


def get_manufacturing_analytics(*, start_date=None, end_date=None) -> dict:
    qs = ProductionOrder.objects.exclude(status=ProductionOrder.Status.CANCELLED)
    qs = _filter_date_range(qs, "scheduled_date", start_date, end_date)
    rows = list(
        qs.values("planned_quantity", "produced_quantity", "wastage_quantity", "total_cost")
    )
    df = _to_df(rows, ["planned_quantity", "produced_quantity", "wastage_quantity", "total_cost"])
    if df.empty:
        return {
            "order_count": 0,
            "total_planned": 0.0,
            "total_produced": 0.0,
            "total_wastage": 0.0,
            "avg_yield_pct": 0.0,
            "total_cost": 0.0,
        }
    for col in ("planned_quantity", "produced_quantity", "wastage_quantity", "total_cost"):
        df[col] = df[col].astype(float)
    produced = float(np.sum(df["produced_quantity"].to_numpy()))
    wastage = float(np.sum(df["wastage_quantity"].to_numpy()))
    denom = produced + wastage
    yield_pct = round((produced / denom * 100.0), 2) if denom > 0 else 0.0
    return {
        "order_count": int(len(df)),
        "total_planned": round(float(np.sum(df["planned_quantity"].to_numpy())), 2),
        "total_produced": round(produced, 2),
        "total_wastage": round(wastage, 2),
        "avg_yield_pct": yield_pct,
        "total_cost": round(float(np.sum(df["total_cost"].to_numpy())), 2),
    }


def get_full_analytics_dashboard(
    *, start_date=None, end_date=None, warehouse_id=None, category_id=None, product_id=None
) -> dict:
    sales = get_sales_analytics(start_date=start_date, end_date=end_date, warehouse_id=warehouse_id)
    purchases = get_purchase_analytics(start_date=start_date, end_date=end_date, warehouse_id=warehouse_id)
    inventory = get_inventory_analytics(warehouse_id=warehouse_id, category_id=category_id)
    movements = get_stock_movement_analytics(start_date=start_date, end_date=end_date, warehouse_id=warehouse_id)
    manufacturing = get_manufacturing_analytics(start_date=start_date, end_date=end_date)

    return {
        "kpis": {
            "total_sales_revenue": sales["total_revenue"],
            "total_purchase_spend": purchases["total_spend"],
            "net_trading_margin": round(sales["total_revenue"] - purchases["total_spend"], 2),
            "inventory_value": inventory["total_value"],
            "total_customers": Customer.objects.filter(is_active=True).count(),
            "total_suppliers": Supplier.objects.filter(is_active=True).count(),
            "manufacturing_yield_pct": manufacturing["avg_yield_pct"],
            "revenue_growth_pct": sales["revenue_trend_growth_pct"],
        },
        "sales": sales,
        "purchases": purchases,
        "inventory": inventory,
        "movements": movements,
        "manufacturing": manufacturing,
        "top_products": get_product_performance(
            start_date=start_date,
            end_date=end_date,
            category_id=category_id,
            product_id=product_id,
        ),
        "top_customers": get_customer_performance(start_date=start_date, end_date=end_date),
        "supplier_performance": get_supplier_performance(),
    }
