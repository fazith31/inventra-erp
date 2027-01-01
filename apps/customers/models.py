import uuid
from decimal import Decimal

from django.db import models


class Customer(models.Model):
    """Customer master record stored inside each tenant database."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=32, unique=True, db_index=True)
    name = models.CharField(max_length=200, db_index=True)
    company_name = models.CharField(max_length=200, blank=True)
    contact_person = models.CharField(max_length=150, blank=True)
    email = models.EmailField(max_length=255, blank=True)
    phone = models.CharField(max_length=32, blank=True)
    billing_address = models.TextField(blank=True)
    delivery_address = models.TextField(blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=100, blank=True)
    postal_code = models.CharField(max_length=20, blank=True)
    country = models.CharField(max_length=100, default="India")
    tax_id = models.CharField(max_length=64, blank=True)
    payment_terms_days = models.PositiveIntegerField(default=30)
    payment_terms = models.CharField(max_length=100, default="Net 30")
    credit_limit = models.DecimalField(
        max_digits=16, decimal_places=2, default=Decimal("0.00")
    )
    outstanding_balance = models.DecimalField(
        max_digits=16, decimal_places=2, default=Decimal("0.00")
    )
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "customers_customer"
        ordering = ["name"]

    def __str__(self) -> str:
        return f"{self.code} - {self.name}"
