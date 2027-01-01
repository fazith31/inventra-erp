from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import BillOfMaterialsViewSet, ProductionOrderViewSet

app_name = "manufacturing"

router = DefaultRouter()
router.register("boms", BillOfMaterialsViewSet, basename="boms")
router.register("orders", ProductionOrderViewSet, basename="orders")

urlpatterns = [path("", include(router.urls))]
