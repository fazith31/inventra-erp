from rest_framework import serializers

from .models import Customer


class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = (
            "id",
            "code",
            "name",
            "company_name",
            "contact_person",
            "email",
            "phone",
            "billing_address",
            "delivery_address",
            "city",
            "state",
            "postal_code",
            "country",
            "tax_id",
            "payment_terms_days",
            "payment_terms",
            "credit_limit",
            "outstanding_balance",
            "notes",
            "is_active",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "outstanding_balance", "created_at", "updated_at")
