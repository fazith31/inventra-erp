"""Celery application bootstrap for InventoryPro ERP."""
import os

from celery import Celery

env = os.environ.get("DJANGO_ENV", "development").lower()
os.environ.setdefault(
    "DJANGO_SETTINGS_MODULE",
    "config.settings.production" if env == "production" else "config.settings.development",
)

app = Celery("inventorypro")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
