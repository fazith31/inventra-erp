from rest_framework import filters, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.inventory.services import next_doc_number
from apps.sales.models import Invoice, SalesOrder
from apps.sales.serializers import InvoiceSerializer, SalesOrderSerializer
from apps.tenants.permissions import require_tenant_permission

from .models import Customer
from .serializers import CustomerSerializer


class CustomerViewSet(viewsets.ModelViewSet):
    serializer_class = CustomerSerializer
    queryset = Customer.objects.all()
    permission_classes = [require_tenant_permission("customers.manage")]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["code", "name", "company_name", "email", "phone", "tax_id"]
    ordering_fields = ["name", "code", "outstanding_balance", "created_at"]

    def perform_create(self, serializer):
        code = serializer.validated_data.get("code") or next_doc_number("CUST", width=4)
        serializer.save(code=code)

    @action(detail=True, methods=["get"], url_path="sales-history")
    def sales_history(self, request, pk=None):
        customer = self.get_object()
        orders = SalesOrder.objects.filter(customer=customer).select_related("warehouse")
        invoices = Invoice.objects.filter(customer=customer)
        return Response(
            {
                "sales_orders": SalesOrderSerializer(orders, many=True).data,
                "invoices": InvoiceSerializer(invoices, many=True).data,
                "outstanding_balance": customer.outstanding_balance,
            }
        )
