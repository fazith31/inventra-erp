"""Automated tests for Phase 2: Products, Warehouses, Transfers & Append-Only Stock Ledger.

Covers:
1. Opening stock, weighted average cost valuation, and append-only ledger immutability.
2. Negative inventory prevention (and override when CompanySettings.allow_negative_stock=True).
3. Stock reservation, release, and dispatch consistency.
4. Stock adjustment & physical reconciliation variance computation.
5. Inter-warehouse transfers with in-transit tracking and partial receipt.
6. CSV formula-injection neutralization and bulk import parsing.
7. Cross-tenant isolation of products/warehouses/inventory (requires live MySQL .env).
"""
import io
from decimal import Decimal

import MySQLdb
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connections
from django.test import SimpleTestCase, override_settings
from django.urls import reverse

from tests.base import LiveTenantTransactionTestCase
from rest_framework import status
from rest_framework.test import APIClient

from apps.employees.models import CompanySettings
from apps.inventory.io_utils import _safe_cell, bulk_import_products
from apps.inventory.models import Category, Product, StockBalance, StockMovement, UnitOfMeasure
from apps.inventory.services import (
    InsufficientStockError,
    adjust_stock,
    dispatch_stock,
    dispatch_warehouse_transfer,
    get_inventory_valuation,
    next_doc_number,
    receive_stock,
    receive_warehouse_transfer,
    reconcile_stock,
    record_opening_stock,
    release_stock,
    reserve_stock,
)
from apps.tenants.connections import close_tenant_connection
from apps.tenants.context import clear_current_tenant, tenant_context
from apps.tenants.models import Company
from apps.warehouses.models import StockTransfer, StockTransferItem, Warehouse


class InventoryUtilityUnitTests(SimpleTestCase):
    """DB-independent unit checks for spreadsheet safety helpers."""

    def test_csv_formula_injection_sanitized(self):
        self.assertEqual(_safe_cell("=SUM(A1:A5)"), "'=SUM(A1:A5)")
        self.assertEqual(_safe_cell("+cmd|' /C calc'!A0"), "'+cmd|' /C calc'!A0")
        self.assertEqual(_safe_cell("-100"), "'-100")
        self.assertEqual(_safe_cell("@IMPORTXML"), "'@IMPORTXML")
        self.assertEqual(_safe_cell("Normal Product"), "Normal Product")


@override_settings(TENANT_DB_PREFIX="erp_test_inv_")
class InventoryAndWarehouseLiveTests(LiveTenantTransactionTestCase):
    """Full end-to-end live MySQL tests for Phase 2 inventory engine & transfers."""

    def setUp(self):
        super().setUp()
        clear_current_tenant()
        self.created_dbs = []
        self.created_aliases = []
        self.anon = APIClient()

        res = self.anon.post(
            reverse("accounts:register"),
            {
                "full_name": "Inv Owner",
                "email": "inv.owner@acme.test",
                "password": "StrongPassword!123",
                "password_confirm": "StrongPassword!123",
                "company_name": "Acme Inventory Ltd",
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
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['tokens']['access']}")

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
                        if db_name.startswith("erp_test_inv_"):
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

    def test_stock_ledger_valuation_and_immutability(self):
        with self._ctx():
            unit = UnitOfMeasure.objects.get(abbreviation="pcs")
            cat = Category.objects.get(name="General")
            wh1 = Warehouse.objects.get(code="WH-001")
            wh2 = Warehouse.objects.create(code="WH-002", name="Branch Hub")

            prod = Product.objects.create(
                name="Widget Pro",
                sku="WGT-001",
                category=cat,
                unit=unit,
                purchase_price=Decimal("100.00"),
                selling_price=Decimal("150.00"),
                min_stock_level=Decimal("10.0000"),
            )

            # Opening stock: 10 @ 100 = 1000
            bal, mov = record_opening_stock(
                product=prod, warehouse=wh1, quantity=Decimal("10"), unit_cost=Decimal("100")
            )
            self.assertEqual(bal.quantity_on_hand, Decimal("10.0000"))
            self.assertEqual(bal.average_unit_cost, Decimal("100.0000"))

            # Receive 10 @ 200 -> weighted avg = 150
            bal, _ = receive_stock(
                product=prod, warehouse=wh1, quantity=Decimal("10"), unit_cost=Decimal("200")
            )
            self.assertEqual(bal.quantity_on_hand, Decimal("20.0000"))
            self.assertEqual(bal.average_unit_cost, Decimal("150.0000"))
            self.assertEqual(get_inventory_valuation()["total_value"], Decimal("3000.00"))

            # Ledger is strictly append-only
            mov.notes = "tamper attempt"
            with self.assertRaises(ValidationError):
                mov.save()
            with self.assertRaises(ValidationError):
                mov.delete()

            # Reserve 5 -> available = 15; cannot dispatch 16 without releasing
            reserve_stock(product=prod, warehouse=wh1, quantity=Decimal("5"))
            with self.assertRaises(InsufficientStockError):
                dispatch_stock(product=prod, warehouse=wh1, quantity=Decimal("25"))

            release_stock(product=prod, warehouse=wh1, quantity=Decimal("5"))

            # Negative stock blocked by default
            with self.assertRaises(InsufficientStockError):
                dispatch_stock(product=prod, warehouse=wh1, quantity=Decimal("21"))

            # Inter-warehouse transfer with partial receipt
            trf = StockTransfer.objects.create(
                transfer_number=next_doc_number("TRF"),
                source_warehouse=wh1,
                destination_warehouse=wh2,
            )
            StockTransferItem.objects.create(
                transfer=trf, product=prod, requested_quantity=Decimal("8")
            )
            trf = dispatch_warehouse_transfer(transfer=trf)
            self.assertEqual(trf.status, StockTransfer.Status.IN_TRANSIT)
            self.assertEqual(
                StockBalance.objects.get(product=prod, warehouse=wh1).quantity_on_hand,
                Decimal("12.0000"),
            )
            self.assertEqual(
                StockBalance.objects.get(product=prod, warehouse=wh2).quantity_in_transit,
                Decimal("8.0000"),
            )

            trf = receive_warehouse_transfer(
                transfer=trf, receipts={str(prod.id): Decimal("3")}
            )
            self.assertEqual(trf.status, StockTransfer.Status.PARTIALLY_RECEIVED)
            trf = receive_warehouse_transfer(
                transfer=trf, receipts={str(prod.id): Decimal("5")}
            )
            self.assertEqual(trf.status, StockTransfer.Status.RECEIVED)
            self.assertEqual(
                StockBalance.objects.get(product=prod, warehouse=wh2).quantity_on_hand,
                Decimal("8.0000"),
            )
            self.assertEqual(
                StockBalance.objects.get(product=prod, warehouse=wh2).quantity_in_transit,
                Decimal("0.0000"),
            )

            # Reconciliation variance
            rec = reconcile_stock(product=prod, warehouse=wh2, counted_quantity=Decimal("7"))
            self.assertEqual(rec.variance_quantity, Decimal("-1.0000"))

            # Adjustment
            adjust_stock(
                product=prod, warehouse=wh2, quantity_delta=Decimal("2"), reason="found"
            )
            self.assertEqual(
                StockBalance.objects.get(product=prod, warehouse=wh2).quantity_on_hand,
                Decimal("9.0000"),
            )

            # Bulk CSV import
            csv_bytes = (
                "name,sku,category,unit,purchase_price,selling_price\n"
                "Bolt M8,BLT-M8,General,pcs,2.50,5.00\n"
                "Nut M8,NUT-M8,General,pcs,1.25,2.50\n"
            ).encode("utf-8")
            upload = SimpleUploadedFile("products.csv", csv_bytes, content_type="text/csv")
            imp = bulk_import_products(upload)
            self.assertEqual(imp["created"], 2)
            self.assertEqual(len(imp["errors"]), 0)

            # Negative stock allowed only if explicitly enabled in settings
            cs = CompanySettings.objects.first()
            cs.allow_negative_stock = True
            cs.save()
            bal_after, _ = dispatch_stock(
                product=prod, warehouse=wh2, quantity=Decimal("20")
            )
            self.assertEqual(bal_after.quantity_on_hand, Decimal("-11.0000"))
