"""Default SaaS subscription plans (Starter, Business, Enterprise)."""
from decimal import Decimal

from .models import SubscriptionPlan

DEFAULT_PLANS = [
    {
        "code": "starter",
        "name": "Starter",
        "description": "Essential inventory, warehouse, purchasing, and sales workflows for small businesses.",
        "monthly_price": Decimal("1499.00"),
        "annual_price": Decimal("14990.00"),
        "max_employees": 5,
        "max_warehouses": 1,
        "max_products": 500,
        "max_monthly_transactions": 1000,
        "has_reports": True,
        "has_manufacturing": False,
        "has_advanced_analytics": False,
        "sort_order": 1,
    },
    {
        "code": "business",
        "name": "Business",
        "description": "Multi-warehouse ERP with Pandas analytics, exports, and growing team limits.",
        "monthly_price": Decimal("4999.00"),
        "annual_price": Decimal("49990.00"),
        "max_employees": 25,
        "max_warehouses": 5,
        "max_products": 10000,
        "max_monthly_transactions": 25000,
        "has_reports": True,
        "has_manufacturing": True,
        "has_advanced_analytics": True,
        "sort_order": 2,
    },
    {
        "code": "enterprise",
        "name": "Enterprise",
        "description": "Unlimited scale across warehouses, products, employees, manufacturing, and analytics.",
        "monthly_price": Decimal("14999.00"),
        "annual_price": Decimal("149990.00"),
        "max_employees": 0,
        "max_warehouses": 0,
        "max_products": 0,
        "max_monthly_transactions": 0,
        "has_reports": True,
        "has_manufacturing": True,
        "has_advanced_analytics": True,
        "sort_order": 3,
    },
]


def seed_default_plans():
    plans = []
    for cfg in DEFAULT_PLANS:
        plan, _ = SubscriptionPlan.objects.using("default").update_or_create(
            code=cfg["code"], defaults=cfg
        )
        plans.append(plan)
    return plans
