import uuid

from django.db import models


class ReportJob(models.Model):
    """Tracks report export jobs (supports sync dev execution or Celery background tasks)."""

    class ReportType(models.TextChoices):
        INVENTORY = "inventory", "Inventory Valuation Report"
        STOCK_MOVEMENTS = "stock_movements", "Stock Movement Ledger Report"
        WAREHOUSE = "warehouse", "Warehouse Stock Report"
        PURCHASES = "purchases", "Purchase Orders Report"
        SUPPLIERS = "suppliers", "Supplier Performance Report"
        SALES = "sales", "Sales Orders Report"
        CUSTOMERS = "customers", "Customer Balances Report"
        INVOICES = "invoices", "Invoices Report"
        MANUFACTURING = "manufacturing", "Manufacturing & Production Report"
        BUSINESS_PERFORMANCE = "business_performance", "Business Performance Summary"

    class ExportFormat(models.TextChoices):
        CSV = "csv", "CSV"
        EXCEL = "xlsx", "Excel (.xlsx)"
        PDF = "pdf", "PDF"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSING = "processing", "Processing"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    report_type = models.CharField(max_length=40, choices=ReportType.choices, db_index=True)
    export_format = models.CharField(max_length=10, choices=ExportFormat.choices)
    filters = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    file_path = models.CharField(max_length=500, blank=True)
    row_count = models.PositiveIntegerField(default=0)
    error_message = models.TextField(blank=True)

    requested_by_user_id = models.UUIDField(null=True, blank=True)
    requested_by_email = models.EmailField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "reports_job"
        ordering = ["-created_at"]
