"""Automated tests for Phase 3: Suppliers, Purchases, GRNs, Customers, Sales, Shipments, Returns & PDF Invoices."""
from decimal import Decimal
from unittest.mock import MagicMock

import MySQLdb
from django.conf import settings
from django.db import connections
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from tests.base import LiveTenantTransactionTestCase
from rest_framework import status
from rest_framework.test import APIClient

from apps.customers.models import Customer
from apps.inventory.models import Category, Product, StockBalance, UnitOfMeasure
from apps.purchases.models import PurchaseOrder
from apps.purchases.services import (
    approve_purchase_order,
    compute_po_line_totals,
    create_purchase_order,
    post_goods_receipt,
    record_supplier_payment,
    submit_po_for_approval,
)
from apps.sales.models import Invoice, SalesOrder
from apps.sales.pdf import render_invoice_pdf_bytes
from apps.sales.services import (
    cancel_sales_order,
    confirm_sales_order,
    create_sales_order,
    create_shipment,
    generate_invoice_from_sales_order,
    process_sales_return,
    record_invoice_payment,
)
from apps.suppliers.models import Supplier
from apps.tenants.connections import close_tenant_connection
from apps.tenants.context import clear_current_tenant, tenant_context
from apps.tenants.models import Company
from apps.warehouses.models import Warehouse


class PurchaseSalesUnitTests(SimpleTestCase):
    """DB-independent unit checks for decimal pricing and PDF generation."""

    def test_po_line_total_decimal_accuracy(self):
        res = compute_po_line_totals(
            quantity=Decimal("10"),
            unit_price=Decimal("150.00"),
            discount_amount=Decimal("100.00"),
            tax_percentage=Decimal("18.00"),
        )
        self.assertEqual(res["gross"], Decimal("1500.00"))
        self.assertEqual(res["taxable"], Decimal("1400.00"))
        self.assertEqual(res["tax_amount"], Decimal("252.00"))
        self.assertEqual(res["line_total"], Decimal("1652.00"))

    def test_pdf_generator_escapes_xml_and_outputs_valid_pdf(self):
        fake_item = MagicMock(
            product_sku="SKU-1",
            product_name="Bolts & Nuts <M10>",
            quantity=Decimal("5.0000"),
            unit_price=Decimal("20.00"),
            discount_amount=Decimal("0.00"),
            tax_percentage=Decimal("18.00"),
            line_total=Decimal("118.00"),
        )
        fake_invoice = MagicMock(
            invoice_number="INV-000001",
            invoice_date="2027-01-01",
            due_date="2027-01-31",
            currency="INR",
            company_snapshot={"name": "Alpha & Beta <Co>", "address": "1 Main St"},
            customer_snapshot={"name": "Customer <VIP>", "billing_address": "2 Park Ave"},
            subtotal=Decimal("100.00"),
            discount_total=Decimal("0.00"),
            tax_total=Decimal("18.00"),
            grand_total=Decimal("118.00"),
            amount_paid=Decimal("0.00"),
            balance_due=Decimal("118.00"),
            notes="Thanks & regards <team>",
        )
        fake_invoice.get_payment_status_display.return_value = "Unpaid"
        fake_invoice.items.all.return_value = [fake_item]

        pdf_bytes = render_invoice_pdf_bytes(fake_invoice)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        self.assertGreater(len(pdf_bytes), 500)


@override_settings(TENANT_DB_PREFIX="erp_test_p3_")
class PurchaseAndSalesLiveTests(LiveTenantTransactionTestCase):
    """End-to-end live MySQL workflow tests (PO -> GRN -> SO -> Shipment -> Return -> Invoice)."""

    def setUp(self):
        super().setUp()
        clear_current_tenant()
        self.created_dbs = []
        self.created_aliases = []
        anon = APIClient()
        res = anon.post(
            reverse("accounts:register"),
            {
                "full_name": "Ops Owner",
                "email": "ops.owner@acme.test",
                "password": "StrongPassword!123",
                "password_confirm": "StrongPassword!123",
                "company_name": "Acme Trading Pvt Ltd",
                "currency": "INR",
                "timezone": "Asia/Kolkata",
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)
        self.company = Company.objects.using("default").get(id=res.data["company"]["id"])
        self.tdb = self.company.tenant_database
        self.created_dbs.append(self.tdb.db_name)
        self.created_aliases.append(self.tdb.db_alias)

    def tearDown(self):
        clear_current_tenant()
        for alias in self.created_aliases:
            close_tenant_connection(alias)
            connections.databases.pop(alias, None)
            settings.DATABASES.pop(alias, None)
        if self.created_dbs:
            conn = MySQLdb.connect(
                host=settings.TENANT_PROVISION_DB_HOST,
                port=int(settings.TENANT_PROVISION_DB_PORT),
                user=settings.TENANT_PROVISION_DB_USER,
                passwd=settings.TENANT_PROVISION_DB_PASSWORD,
                autocommit=True,
            )
            try:
                with conn.cursor() as cursor:
                    for db_name in self.created_dbs:
                        if db_name.startswith("erp_test_p3_"):
                            cursor.execute(f"DROP DATABASE IF EXISTS `{db_name}`")
            finally:
                conn.close()
        super().tearDown()

    def _ctx(self):
        return tenant_context(
            company_id=self.company.id,
            tenant_code=self.company.tenant_code,
            company_name=self.company.name,
            db_alias=self.tdb.db_alias,
        )

    def test_full_purchase_and_sales_lifecycle(self):
        with self._ctx():
            unit = UnitOfMeasure.objects.get(abbreviation="pcs")
            cat = Category.objects.get(name="General")
            wh = Warehouse.objects.get(code="WH-001")
            product = Product.objects.create(
                name="Gearbox Unit",
                sku="GBX-100",
                category=cat,
                unit=unit,
                purchase_price=Decimal("100.00"),
                selling_price=Decimal("180.00"),
                tax_percentage=Decimal("18.00"),
            )
            supplier = Supplier.objects.create(code="SUP-0001", name="Apex Parts")
            customer = Customer.objects.create(code="CUST-0001", name="Metro Motors")

            # 1. PO create + approve MUST NOT change stock
            po = create_purchase_order(
                supplier=supplier,
                warehouse=wh,
                items_data=[{"product": product, "quantity": Decimal("20"), "unit_price": Decimal("100.00")}],
            )
            po = submit_po_for_approval(po=po)
            po = approve_purchase_order(po=po)
            self.assertEqual(po.status, PurchaseOrder.Status.APPROVED)
            self.assertFalse(StockBalance.objects.filter(product=product, warehouse=wh).exists())

            # 2. Partial GRN (12 accepted, 2 damaged) -> stock increases ONLY by 12
            po_item = po.items.first()
            post_goods_receipt(
                po=po,
                receipt_lines=[
                    {"po_item_id": po_item.id, "accepted_quantity": Decimal("12"), "damaged_quantity": Decimal("2")}
                ],
            )
            po.refresh_from_db()
            self.assertEqual(po.status, PurchaseOrder.Status.PARTIALLY_RECEIVED)
            self.assertEqual(
                StockBalance.objects.get(product=product, warehouse=wh).quantity_on_hand,
                Decimal("12.0000"),
            )

            # 3. Complete remaining 8 units
            post_goods_receipt(
                po=po,
                receipt_lines=[{"po_item_id": po_item.id, "accepted_quantity": Decimal("8")}],
            )
            po.refresh_from_db()
            self.assertEqual(po.status, PurchaseOrder.Status.RECEIVED)
            self.assertEqual(
                StockBalance.objects.get(product=product, warehouse=wh).quantity_on_hand,
                Decimal("20.0000"),
            )
            supplier.refresh_from_db()
            self.assertEqual(supplier.outstanding_balance, po.grand_total)
            record_supplier_payment(supplier=supplier, amount=Decimal("500.00"))

            # 4. SO confirm RESERVES stock; cancel RELEASES it
            so_cancel = create_sales_order(
                customer=customer,
                warehouse=wh,
                items_data=[{"product": product, "quantity": Decimal("5")}],
            )
            so_cancel = confirm_sales_order(so=so_cancel)
            self.assertEqual(
                StockBalance.objects.get(product=product, warehouse=wh).quantity_reserved,
                Decimal("5.0000"),
            )
            cancel_sales_order(so=so_cancel)
            self.assertEqual(
                StockBalance.objects.get(product=product, warehouse=wh).quantity_reserved,
                Decimal("0.0000"),
            )

            # 5. SO confirm (10) -> partial shipment (4) -> final shipment (6)
            so = create_sales_order(
                customer=customer,
                warehouse=wh,
                items_data=[{"product": product, "quantity": Decimal("10")}],
            )
            so = confirm_sales_order(so=so)
            so_item = so.items.first()
            create_shipment(so=so, shipment_lines=[{"so_item_id": so_item.id, "quantity": Decimal("4")}])
            so.refresh_from_db()
            self.assertEqual(so.status, SalesOrder.Status.PARTIALLY_DISPATCHED)
            bal = StockBalance.objects.get(product=product, warehouse=wh)
            self.assertEqual(bal.quantity_on_hand, Decimal("16.0000"))
            self.assertEqual(bal.quantity_reserved, Decimal("6.0000"))

            create_shipment(so=so, shipment_lines=[{"so_item_id": so_item.id, "quantity": Decimal("6")}])
            so.refresh_from_db()
            self.assertEqual(so.status, SalesOrder.Status.DISPATCHED)
            bal.refresh_from_db()
            self.assertEqual(bal.quantity_on_hand, Decimal("10.0000"))
            self.assertEqual(bal.quantity_reserved, Decimal("0.0000"))

            # 6. Return 2 restockable units -> stock becomes 12
            process_sales_return(
                so=so,
                return_lines=[{"so_item_id": so_item.id, "quantity": Decimal("2"), "restock": True}],
            )
            bal.refresh_from_db()
            self.assertEqual(bal.quantity_on_hand, Decimal("12.0000"))

            # 7. Auto invoice + PDF + payment
            inv = generate_invoice_from_sales_order(so=so)
            self.assertEqual(inv.payment_status, Invoice.PaymentStatus.UNPAID)
            self.assertTrue(render_invoice_pdf_bytes(inv).startswith(b"%PDF-"))
            record_invoice_payment(invoice=inv, amount=inv.grand_total)
            inv.refresh_from_db()
            self.assertEqual(inv.payment_status, Invoice.PaymentStatus.PAID)
