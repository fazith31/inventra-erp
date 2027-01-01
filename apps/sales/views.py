from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, generics, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.inventory.services import InventoryError
from apps.tenants.permissions import require_tenant_permission

from .models import Invoice, InvoicePayment, SalesOrder, SalesReturn, Shipment
from .pdf import invoice_pdf_response
from .serializers import (
    InvoicePaymentSerializer,
    InvoiceSerializer,
    SalesOrderSerializer,
    SalesReturnCreateSerializer,
    SalesReturnSerializer,
    ShipmentCreateSerializer,
    ShipmentSerializer,
)
from .services import (
    cancel_sales_order,
    confirm_sales_order,
    create_sales_order,
    create_shipment,
    generate_invoice_from_sales_order,
    mark_sales_order_processing,
    process_sales_return,
    record_invoice_payment,
)


class SalesOrderViewSet(viewsets.ModelViewSet):
    serializer_class = SalesOrderSerializer
    queryset = (
        SalesOrder.objects.select_related("customer", "warehouse")
        .prefetch_related("items", "items__product")
        .all()
    )
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ["customer", "warehouse", "status"]
    search_fields = ["so_number", "customer__name"]
    ordering_fields = ["order_date", "grand_total", "created_at"]

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [require_tenant_permission("sales.view")()]
        if self.action in ("confirm", "cancel", "processing"):
            return [require_tenant_permission("sales.approve")()]
        if self.action == "generate_invoice":
            return [require_tenant_permission("invoices.manage")()]
        return [require_tenant_permission("sales.create")()]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        items_data = serializer.validated_data.pop("items_input", [])
        try:
            so = create_sales_order(
                customer=serializer.validated_data["customer"],
                warehouse=serializer.validated_data["warehouse"],
                items_data=items_data,
                expected_dispatch_date=serializer.validated_data.get("expected_dispatch_date"),
                notes=serializer.validated_data.get("notes", ""),
                actor_user=request.user,
            )
        except InventoryError as exc:
            return Response({"success": False, "error": {"detail": str(exc)}}, status=400)
        return Response(SalesOrderSerializer(so).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        try:
            so = confirm_sales_order(so=self.get_object(), actor_user=request.user)
        except InventoryError as exc:
            return Response({"success": False, "error": {"detail": str(exc)}}, status=400)
        return Response(SalesOrderSerializer(so).data)

    @action(detail=True, methods=["post"])
    def processing(self, request, pk=None):
        try:
            so = mark_sales_order_processing(so=self.get_object())
        except InventoryError as exc:
            return Response({"success": False, "error": {"detail": str(exc)}}, status=400)
        return Response(SalesOrderSerializer(so).data)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        try:
            so = cancel_sales_order(so=self.get_object(), actor_user=request.user)
        except InventoryError as exc:
            return Response({"success": False, "error": {"detail": str(exc)}}, status=400)
        return Response(SalesOrderSerializer(so).data)

    @action(detail=True, methods=["post"], url_path="generate-invoice")
    def generate_invoice(self, request, pk=None):
        try:
            inv = generate_invoice_from_sales_order(
                so=self.get_object(), actor_user=request.user
            )
        except InventoryError as exc:
            return Response({"success": False, "error": {"detail": str(exc)}}, status=400)
        return Response(InvoiceSerializer(inv).data, status=status.HTTP_201_CREATED)


class ShipmentViewSet(viewsets.ModelViewSet):
    serializer_class = ShipmentSerializer
    http_method_names = ["get", "post", "head", "options"]
    queryset = (
        Shipment.objects.select_related("sales_order", "warehouse")
        .prefetch_related("items", "items__product")
        .all()
    )

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [require_tenant_permission("sales.view")()]
        return [require_tenant_permission("sales.dispatch")()]

    def create(self, request, *args, **kwargs):
        serializer = ShipmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            shipment = create_shipment(
                so=serializer.validated_data["sales_order"],
                shipment_lines=serializer.validated_data["lines"],
                carrier=serializer.validated_data.get("carrier", ""),
                tracking_number=serializer.validated_data.get("tracking_number", ""),
                notes=serializer.validated_data.get("notes", ""),
                actor_user=request.user,
            )
        except InventoryError as exc:
            return Response({"success": False, "error": {"detail": str(exc)}}, status=400)
        return Response(ShipmentSerializer(shipment).data, status=status.HTTP_201_CREATED)


class SalesReturnViewSet(viewsets.ModelViewSet):
    serializer_class = SalesReturnSerializer
    http_method_names = ["get", "post", "head", "options"]
    queryset = (
        SalesReturn.objects.select_related("sales_order", "warehouse")
        .prefetch_related("items", "items__product")
        .all()
    )

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [require_tenant_permission("sales.view")()]
        return [require_tenant_permission("sales.dispatch")()]

    def create(self, request, *args, **kwargs):
        serializer = SalesReturnCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            sret = process_sales_return(
                so=serializer.validated_data["sales_order"],
                return_lines=serializer.validated_data["lines"],
                reason=serializer.validated_data.get("reason", ""),
                actor_user=request.user,
            )
        except InventoryError as exc:
            return Response({"success": False, "error": {"detail": str(exc)}}, status=400)
        return Response(SalesReturnSerializer(sret).data, status=status.HTTP_201_CREATED)


class InvoiceViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = InvoiceSerializer
    permission_classes = [require_tenant_permission("invoices.manage")]
    queryset = Invoice.objects.select_related("customer", "sales_order").prefetch_related("items").all()
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ["customer", "payment_status"]
    search_fields = ["invoice_number", "customer__name"]

    @action(detail=True, methods=["get"])
    def pdf(self, request, pk=None):
        invoice = self.get_object()
        return invoice_pdf_response(invoice)


class InvoicePaymentListCreateAPIView(generics.ListCreateAPIView):
    serializer_class = InvoicePaymentSerializer
    permission_classes = [require_tenant_permission("invoices.manage")]
    queryset = InvoicePayment.objects.select_related("invoice").all()

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            pay = record_invoice_payment(
                invoice=serializer.validated_data["invoice"],
                amount=serializer.validated_data["amount"],
                payment_method=serializer.validated_data.get(
                    "payment_method", InvoicePayment.Method.BANK_TRANSFER
                ),
                reference=serializer.validated_data.get("reference", ""),
                notes=serializer.validated_data.get("notes", ""),
                actor_user=request.user,
            )
        except InventoryError as exc:
            return Response({"success": False, "error": {"detail": str(exc)}}, status=400)
        return Response(InvoicePaymentSerializer(pay).data, status=status.HTTP_201_CREATED)
