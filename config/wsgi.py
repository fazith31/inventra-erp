"""WSGI config for InventoryPro ERP."""
import os

from django.core.wsgi import get_wsgi_application

env = os.environ.get("DJANGO_ENV", "development").lower()
os.environ.setdefault(
    "DJANGO_SETTINGS_MODULE",
    "config.settings.production" if env == "production" else "config.settings.development",
)

application = get_wsgi_application()
