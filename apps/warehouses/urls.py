from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import StockTransferViewSet, WarehouseViewSet

app_name = "warehouses"

router = DefaultRouter()
router.register("locations", WarehouseViewSet, basename="locations")
router.register("transfers", StockTransferViewSet, basename="transfers")

urlpatterns = [
    path("", include(router.urls)),
]
