from rest_framework import serializers

from .models import Supplier


class SupplierSerializer(serializers.ModelSerializer):
    class Meta:
        model = Supplier
        fields = (
            "id",
            "code",
            "name",
            "contact_person",
            "email",
            "phone",
            "address",
            "city",
            "state",
            "postal_code",
            "country",
            "tax_id",
            "payment_terms_days",
            "payment_terms",
            "outstanding_balance",
            "notes",
            "is_active",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "outstanding_balance", "created_at", "updated_at")
