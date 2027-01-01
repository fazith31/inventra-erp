"""ASGI config for InventoryPro ERP."""
import os

from django.core.asgi import get_asgi_application

env = os.environ.get("DJANGO_ENV", "development").lower()
os.environ.setdefault(
    "DJANGO_SETTINGS_MODULE",
    "config.settings.production" if env == "production" else "config.settings.development",
)

application = get_asgi_application()
