from rest_framework import serializers

from .models import PaymentRecord, Subscription, SubscriptionPlan


class SubscriptionPlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = SubscriptionPlan
        fields = (
            "id",
            "code",
            "name",
            "description",
            "monthly_price",
            "annual_price",
            "currency",
            "max_employees",
            "max_warehouses",
            "max_products",
            "max_monthly_transactions",
            "has_reports",
            "has_manufacturing",
            "has_advanced_analytics",
            "is_active",
        )


class SubscriptionSerializer(serializers.ModelSerializer):
    plan = SubscriptionPlanSerializer(read_only=True)
    is_valid_access = serializers.BooleanField(read_only=True)

    class Meta:
        model = Subscription
        fields = (
            "id",
            "plan",
            "billing_cycle",
            "status",
            "current_period_start",
            "current_period_end",
            "auto_renew",
            "is_valid_access",
        )


class PaymentRecordSerializer(serializers.ModelSerializer):
    plan_name = serializers.CharField(source="plan.name", read_only=True, default=None)

    class Meta:
        model = PaymentRecord
        fields = (
            "id",
            "plan_name",
            "billing_cycle",
            "amount",
            "currency",
            "status",
            "razorpay_order_id",
            "razorpay_payment_id",
            "razorpay_signature_verified",
            "dev_mode",
            "description",
            "paid_at",
            "created_at",
        )
