from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    CategoryViewSet,
    InventoryValuationAPIView,
    LowStockAlertsAPIView,
    OpeningStockAPIView,
    ProductViewSet,
    StockAdjustmentListCreateAPIView,
    StockBalanceListAPIView,
    StockMovementListAPIView,
    StockReconciliationListCreateAPIView,
    UnitOfMeasureViewSet,
)

app_name = "inventory"

router = DefaultRouter()
router.register("categories", CategoryViewSet, basename="categories")
router.register("units", UnitOfMeasureViewSet, basename="units")
router.register("products", ProductViewSet, basename="products")

urlpatterns = [
    path("balances/", StockBalanceListAPIView.as_view(), name="balances"),
    path("movements/", StockMovementListAPIView.as_view(), name="movements"),
    path("opening-stock/", OpeningStockAPIView.as_view(), name="opening-stock"),
    path("adjustments/", StockAdjustmentListCreateAPIView.as_view(), name="adjustments"),
    path("reconciliations/", StockReconciliationListCreateAPIView.as_view(), name="reconciliations"),
    path("valuation/", InventoryValuationAPIView.as_view(), name="valuation"),
    path("low-stock/", LowStockAlertsAPIView.as_view(), name="low-stock"),
    path("", include(router.urls)),
]
