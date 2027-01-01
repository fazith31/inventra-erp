"""Development settings for InventoryPro ERP."""
from .base import *  # noqa: F401, F403

DEBUG = True

# Allow broader local hosts in dev
if "localhost" not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append("localhost")
if "127.0.0.1" not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append("127.0.0.1")

# Use console email backend in development unless overridden
EMAIL_BACKEND = config(  # noqa: F405
    "EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend"
)

# Relax throttling during local automated testing if needed
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"] = {  # noqa: F405
    "anon": "200/minute",
    "user": "1000/minute",
    "auth": "60/minute",
    "register": "30/minute",
}

SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SECURE_SSL_REDIRECT = False
