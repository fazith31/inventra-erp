"""Automated tests for Phase 4: Manufacturing BOM/Production, Pandas/NumPy Analytics & Reports."""
from decimal import Decimal

import numpy as np
import pandas as pd
from django.test import SimpleTestCase

from apps.manufacturing.services import calculate_required_quantity
from apps.reports.services import render_report_bytes


class ManufacturingAnalyticsUnitTests(SimpleTestCase):
    """DB-independent tests validating BOM math, Pandas/NumPy runtime, and CSV/XLSX/PDF exports."""

    def test_bom_material_requirement_with_wastage(self):
        # 2 raw units per batch of 1 finished unit; plan 10 finished; 5% wastage => 21.0000
        req = calculate_required_quantity(
            qty_per_batch=Decimal("2.0000"),
            bom_output_qty=Decimal("1.0000"),
            planned_qty=Decimal("10.0000"),
            wastage_pct=Decimal("5.00"),
        )
        self.assertEqual(req, Decimal("21.0000"))

    def test_pandas_and_numpy_runtime_and_moving_average(self):
        df = pd.DataFrame(
            {"day": ["2027-01-01", "2027-01-02", "2027-01-03"], "val": [100.0, 200.0, 300.0]}
        )
        self.assertEqual(float(np.sum(df["val"].to_numpy())), 600.0)
        avg = df["val"].rolling(window=2, min_periods=1).mean().iloc[-1]
        self.assertEqual(float(avg), 250.0)

    def test_report_exports_csv_xlsx_pdf(self):
        headers = ["SKU", "Name", "Value"]
        rows = [["SKU-1", "=HYPERLINK('evil')", "100.00"]]

        csv_bytes, csv_mime, csv_ext = render_report_bytes("Test Report", headers, rows, "csv")
        self.assertEqual(csv_ext, "csv")
        self.assertIn("text/csv", csv_mime)
        self.assertIn(b"'=HYPERLINK", csv_bytes)  # Formula-injection neutralized

        xlsx_bytes, _mime, xlsx_ext = render_report_bytes("Test Report", headers, rows, "xlsx")
        self.assertEqual(xlsx_ext, "xlsx")
        self.assertTrue(xlsx_bytes.startswith(b"PK"))  # Valid OOXML zip archive

        pdf_bytes, pdf_mime, pdf_ext = render_report_bytes("Test Report", headers, rows, "pdf")
        self.assertEqual(pdf_ext, "pdf")
        self.assertEqual(pdf_mime, "application/pdf")
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
