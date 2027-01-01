"""Default units of measure & sample categories seeded for new tenant databases."""
from .models import Category, UnitOfMeasure

DEFAULT_UNITS = [
    ("Piece", "pcs"),
    ("Kilogram", "kg"),
    ("Gram", "g"),
    ("Liter", "ltr"),
    ("Milliliter", "ml"),
    ("Box", "box"),
    ("Meter", "mtr"),
    ("Set", "set"),
    ("Dozen", "doz"),
]

DEFAULT_CATEGORIES = [
    "General",
    "Raw Materials",
    "Finished Goods",
    "Packaging",
    "Consumables",
]


def seed_default_inventory_metadata():
    for name, abbr in DEFAULT_UNITS:
        UnitOfMeasure.objects.get_or_create(
            abbreviation=abbr,
            defaults={"name": name, "is_active": True},
        )
    for cat_name in DEFAULT_CATEGORIES:
        Category.objects.get_or_create(
            name=cat_name,
            defaults={"is_active": True},
        )
