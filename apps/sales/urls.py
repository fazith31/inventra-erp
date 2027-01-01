from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    InvoicePaymentListCreateAPIView,
    InvoiceViewSet,
    SalesOrderViewSet,
    SalesReturnViewSet,
    ShipmentViewSet,
)

app_name = "sales"

router = DefaultRouter()
router.register("orders", SalesOrderViewSet, basename="orders")
router.register("shipments", ShipmentViewSet, basename="shipments")
router.register("returns", SalesReturnViewSet, basename="returns")
router.register("invoices", InvoiceViewSet, basename="invoices")

urlpatterns = [
    path("payments/", InvoicePaymentListCreateAPIView.as_view(), name="payments"),
    path("", include(router.urls)),
]
