from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.tenants.permissions import HasVerifiedTenant

from .models import PaymentRecord, Subscription, SubscriptionPlan
from .razorpay_service import (
    BillingError,
    confirm_checkout_payment,
    create_checkout_order,
    process_razorpay_webhook,
)
from .serializers import (
    PaymentRecordSerializer,
    SubscriptionPlanSerializer,
    SubscriptionSerializer,
)


class SubscriptionPlanListAPIView(generics.ListAPIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = SubscriptionPlanSerializer
    queryset = SubscriptionPlan.objects.using("default").filter(is_active=True)
    pagination_class = None


class CurrentSubscriptionAPIView(APIView):
    permission_classes = [HasVerifiedTenant]
    serializer_class = SubscriptionSerializer

    def get(self, request):
        sub = (
            Subscription.objects.using("default")
            .select_related("plan")
            .filter(company=request.tenant_company)
            .first()
        )
        return Response(
            {
                "success": True,
                "subscription": SubscriptionSerializer(sub).data if sub else None,
            }
        )


class CreateCheckoutAPIView(APIView):
    permission_classes = [HasVerifiedTenant]

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        plan_code = request.data.get("plan_code")
        billing_cycle = request.data.get("billing_cycle", Subscription.Cycle.MONTHLY)
        plan = (
            SubscriptionPlan.objects.using("default")
            .filter(code=plan_code, is_active=True)
            .first()
        )
        if plan is None:
            return Response(
                {"success": False, "error": {"detail": "Invalid subscription plan."}},
                status=status.HTTP_404_NOT_FOUND,
            )
        try:
            payment = create_checkout_order(
                company=request.tenant_company, plan=plan, billing_cycle=billing_cycle
            )
        except BillingError as exc:
            return Response({"success": False, "error": {"detail": str(exc)}}, status=400)
        return Response(
            {"success": True, "order": PaymentRecordSerializer(payment).data},
            status=status.HTTP_201_CREATED,
        )


class VerifyCheckoutPaymentAPIView(APIView):
    permission_classes = [HasVerifiedTenant]

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        try:
            payment, sub = confirm_checkout_payment(
                company=request.tenant_company,
                order_id=request.data.get("razorpay_order_id", ""),
                payment_id=request.data.get("razorpay_payment_id", ""),
                signature=request.data.get("razorpay_signature", ""),
                actor_user=request.user,
            )
        except BillingError as exc:
            return Response({"success": False, "error": {"detail": str(exc)}}, status=400)
        return Response(
            {
                "success": True,
                "payment": PaymentRecordSerializer(payment).data,
                "subscription": SubscriptionSerializer(sub).data,
            }
        )


class CancelSubscriptionAPIView(APIView):
    permission_classes = [HasVerifiedTenant]

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        sub = (
            Subscription.objects.using("default")
            .filter(company=request.tenant_company)
            .first()
        )
        if sub is None:
            return Response({"success": False, "error": {"detail": "No active subscription."}}, status=404)
        sub.status = Subscription.Status.CANCELLED
        sub.auto_renew = False
        sub.cancelled_at = timezone.now()
        sub.save(using="default", update_fields=["status", "auto_renew", "cancelled_at", "updated_at"])
        return Response({"success": True, "subscription": SubscriptionSerializer(sub).data})


class PaymentHistoryAPIView(generics.ListAPIView):
    permission_classes = [HasVerifiedTenant]
    serializer_class = PaymentRecordSerializer

    def get_queryset(self):
        return PaymentRecord.objects.using("default").select_related("plan").filter(
            company=self.request.tenant_company
        )


class RazorpayWebhookAPIView(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        signature = request.headers.get("X-Razorpay-Signature", "")
        event_id = request.headers.get("X-Razorpay-Event-Id", "")
        res = process_razorpay_webhook(
            raw_body=request.body, signature=signature, event_id=event_id
        )
        return Response(res, status=res.get("http_status", 200))
