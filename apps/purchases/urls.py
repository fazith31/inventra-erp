from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import GoodsReceiptViewSet, PurchaseOrderViewSet, SupplierPaymentListCreateAPIView

app_name = "purchases"

router = DefaultRouter()
router.register("orders", PurchaseOrderViewSet, basename="orders")
router.register("receipts", GoodsReceiptViewSet, basename="receipts")

urlpatterns = [
    path("payments/", SupplierPaymentListCreateAPIView.as_view(), name="payments"),
    path("", include(router.urls)),
]
