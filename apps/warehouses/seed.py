"""Default warehouse seeding for newly provisioned tenant databases."""
from .models import Warehouse


def seed_default_warehouse(*, company, owner_employee=None) -> Warehouse:
    warehouse, _ = Warehouse.objects.get_or_create(
        code="WH-001",
        defaults={
            "name": "Main Warehouse",
            "address": company.address,
            "email": company.email,
            "phone": company.phone,
            "manager": owner_employee,
            "is_default": True,
            "is_active": True,
        },
    )
    return warehouse
