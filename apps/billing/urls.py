from django.urls import path

from .views import (
    CancelSubscriptionAPIView,
    CreateCheckoutAPIView,
    CurrentSubscriptionAPIView,
    PaymentHistoryAPIView,
    RazorpayWebhookAPIView,
    SubscriptionPlanListAPIView,
    VerifyCheckoutPaymentAPIView,
)

app_name = "billing"

urlpatterns = [
    path("plans/", SubscriptionPlanListAPIView.as_view(), name="plans"),
    path("subscription/", CurrentSubscriptionAPIView.as_view(), name="subscription"),
    path("checkout/", CreateCheckoutAPIView.as_view(), name="checkout"),
    path("verify-payment/", VerifyCheckoutPaymentAPIView.as_view(), name="verify-payment"),
    path("cancel/", CancelSubscriptionAPIView.as_view(), name="cancel"),
    path("payments/", PaymentHistoryAPIView.as_view(), name="payments"),
    path("webhooks/razorpay/", RazorpayWebhookAPIView.as_view(), name="razorpay-webhook"),
]
