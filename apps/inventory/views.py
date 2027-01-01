from decimal import Decimal

from django.db.models import Sum, Value
from django.db.models.functions import Coalesce
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, generics, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.tenants.permissions import require_tenant_permission

from .io_utils import bulk_import_products, export_products_csv, export_products_excel
from .models import (
    Category,
    Product,
    StockAdjustment,
    StockBalance,
    StockMovement,
    StockReconciliation,
    UnitOfMeasure,
)
from .serializers import (
    CategorySerializer,
    OpeningStockSerializer,
    ProductSerializer,
    StockAdjustmentInputSerializer,
    StockAdjustmentSerializer,
    StockBalanceSerializer,
    StockMovementSerializer,
    StockReconciliationInputSerializer,
    StockReconciliationSerializer,
    UnitOfMeasureSerializer,
)
from .services import (
    InventoryError,
    adjust_stock,
    get_inventory_valuation,
    get_low_stock_products,
    reconcile_stock,
    record_opening_stock,
)


class CategoryViewSet(viewsets.ModelViewSet):
    serializer_class = CategorySerializer
    queryset = Category.objects.select_related("parent").all()
    filter_backends = [filters.SearchFilter]
    search_fields = ["name", "slug"]

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [require_tenant_permission("products.view")()]
        return [require_tenant_permission("products.manage")()]


class UnitOfMeasureViewSet(viewsets.ModelViewSet):
    serializer_class = UnitOfMeasureSerializer
    queryset = UnitOfMeasure.objects.all()
    pagination_class = None

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [require_tenant_permission("products.view")()]
        return [require_tenant_permission("products.manage")()]


class ProductViewSet(viewsets.ModelViewSet):
    serializer_class = ProductSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["category", "product_type", "is_active"]
    search_fields = ["name", "sku", "barcode", "description"]
    ordering_fields = ["name", "sku", "selling_price", "created_at"]

    def get_queryset(self):
        return (
            Product.objects.select_related("category", "unit")
            .annotate(
                total_on_hand=Coalesce(
                    Sum("stock_balances__quantity_on_hand"), Value(Decimal("0.0000"))
                ),
                total_reserved=Coalesce(
                    Sum("stock_balances__quantity_reserved"), Value(Decimal("0.0000"))
                ),
                total_in_transit=Coalesce(
                    Sum("stock_balances__quantity_in_transit"), Value(Decimal("0.0000"))
                ),
            )
            .all()
        )

    def get_permissions(self):
        if self.action in (
            "list",
            "retrieve",
            "by_barcode",
            "stock_overview",
            "export_csv",
            "export_excel",
        ):
            return [require_tenant_permission("products.view")()]
        return [require_tenant_permission("products.manage")()]

    def perform_create(self, serializer):
        from rest_framework.exceptions import PermissionDenied

        from apps.billing.enforcement import check_plan_quota

        allowed, limit = check_plan_quota(
            self.request.tenant_company,
            "max_products",
            Product.objects.filter(is_active=True).count(),
        )
        if not allowed:
            raise PermissionDenied(
                f"Product limit reached ({limit}) for your current plan. Upgrade to add more products."
            )
        serializer.save()

    @action(detail=True, methods=["post"])
    def archive(self, request, pk=None):
        product = self.get_object()
        product.is_active = False
        product.save(update_fields=["is_active", "updated_at"])
        return Response({"success": True, "is_active": False})

    @action(detail=True, methods=["post"])
    def restore(self, request, pk=None):
        product = self.get_object()
        product.is_active = True
        product.save(update_fields=["is_active", "updated_at"])
        return Response({"success": True, "is_active": True})

    @action(detail=False, methods=["get"], url_path="by-barcode")
    def by_barcode(self, request):
        barcode = (request.query_params.get("barcode") or "").strip()
        if not barcode:
            return Response(
                {"success": False, "error": {"detail": "Provide a barcode query parameter."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        product = self.get_queryset().filter(barcode=barcode).first()
        if product is None:
            return Response(
                {"success": False, "error": {"detail": "No product found for this barcode."}},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(ProductSerializer(product).data)

    @action(detail=True, methods=["get"], url_path="stock-overview")
    def stock_overview(self, request, pk=None):
        product = self.get_object()
        balances = StockBalance.objects.select_related("warehouse", "product", "product__unit").filter(
            product=product
        )
        return Response(
            {
                "product": ProductSerializer(product).data,
                "warehouses": StockBalanceSerializer(balances, many=True).data,
            }
        )

    @action(detail=False, methods=["get"], url_path="export-csv")
    def export_csv(self, request):
        qs = self.filter_queryset(self.get_queryset())
        return export_products_csv(qs)

    @action(detail=False, methods=["get"], url_path="export-excel")
    def export_excel(self, request):
        qs = self.filter_queryset(self.get_queryset())
        return export_products_excel(qs)

    @action(
        detail=False,
        methods=["post"],
        url_path="bulk-import",
        parser_classes=[MultiPartParser],
    )
    def bulk_import(self, request):
        upload = request.FILES.get("file")
        if upload is None:
            return Response(
                {"success": False, "error": {"file": ["Upload a CSV or XLSX file."]}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        result = bulk_import_products(upload)
        return Response({"success": True, **result})


class StockBalanceListAPIView(generics.ListAPIView):
    permission_classes = [require_tenant_permission("inventory.view")]
    serializer_class = StockBalanceSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ["warehouse", "product"]
    search_fields = ["product__sku", "product__name", "warehouse__code"]
    queryset = StockBalance.objects.select_related("product", "product__unit", "warehouse").all()


class StockMovementListAPIView(generics.ListAPIView):
    """Read-only view over the append-only StockMovement ledger."""

    permission_classes = [require_tenant_permission("inventory.view")]
    serializer_class = StockMovementSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ["warehouse", "product", "movement_type"]
    search_fields = ["movement_number", "product__sku", "reference_number"]
    queryset = StockMovement.objects.select_related("product", "warehouse").all()


class OpeningStockAPIView(APIView):
    permission_classes = [require_tenant_permission("inventory.adjust")]
    serializer_class = OpeningStockSerializer

    def post(self, request):
        serializer = OpeningStockSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            balance, movement = record_opening_stock(
                **serializer.validated_data, actor_user=request.user
            )
        except InventoryError as exc:
            return Response(
                {"success": False, "error": {"detail": str(exc)}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            {
                "success": True,
                "balance": StockBalanceSerializer(balance).data,
                "movement": StockMovementSerializer(movement).data,
            },
            status=status.HTTP_201_CREATED,
        )


class StockAdjustmentListCreateAPIView(generics.ListCreateAPIView):
    serializer_class = StockAdjustmentSerializer
    queryset = StockAdjustment.objects.select_related("product", "warehouse").all()

    def get_permissions(self):
        if self.request.method == "GET":
            return [require_tenant_permission("inventory.view")()]
        return [require_tenant_permission("inventory.adjust")()]

    def create(self, request, *args, **kwargs):
        serializer = StockAdjustmentInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            adjustment = adjust_stock(**serializer.validated_data, actor_user=request.user)
        except InventoryError as exc:
            return Response(
                {"success": False, "error": {"detail": str(exc)}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            StockAdjustmentSerializer(adjustment).data, status=status.HTTP_201_CREATED
        )


class StockReconciliationListCreateAPIView(generics.ListCreateAPIView):
    serializer_class = StockReconciliationSerializer
    queryset = StockReconciliation.objects.select_related("product", "warehouse").all()

    def get_permissions(self):
        if self.request.method == "GET":
            return [require_tenant_permission("inventory.view")()]
        return [require_tenant_permission("inventory.adjust")()]

    def create(self, request, *args, **kwargs):
        serializer = StockReconciliationInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            rec = reconcile_stock(**serializer.validated_data, actor_user=request.user)
        except InventoryError as exc:
            return Response(
                {"success": False, "error": {"detail": str(exc)}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            StockReconciliationSerializer(rec).data, status=status.HTTP_201_CREATED
        )


class InventoryValuationAPIView(APIView):
    permission_classes = [require_tenant_permission("inventory.view")]
    serializer_class = StockBalanceSerializer

    def get(self, request):
        warehouse_id = request.query_params.get("warehouse")
        return Response({"success": True, **get_inventory_valuation(warehouse_id=warehouse_id)})


class LowStockAlertsAPIView(generics.ListAPIView):
    permission_classes = [require_tenant_permission("inventory.view")]
    serializer_class = ProductSerializer

    def get_queryset(self):
        return get_low_stock_products()
