"""Base Django settings for InventoryPro ERP.

Multi-Tenant SaaS Architecture:
- `default` database holds central platform tables (users, companies, tenant DB
  registry, memberships, platform config, audit logs).
- Each registered company receives its own isolated MySQL database
  (e.g., `erp_tenant_0001`, `erp_tenant_0002`) registered dynamically at runtime.
"""
from datetime import timedelta
from pathlib import Path

from decouple import Csv, config

BASE_DIR = Path(__file__).resolve().parent.parent.parent

# Core Security
SECRET_KEY = config("DJANGO_SECRET_KEY", default="dev-insecure-change-me-in-env")
DEBUG = config("DJANGO_DEBUG", default=False, cast=bool)
ALLOWED_HOSTS = config("DJANGO_ALLOWED_HOSTS", default="localhost,127.0.0.1", cast=Csv())
CSRF_TRUSTED_ORIGINS = config(
    "CSRF_TRUSTED_ORIGINS",
    default="http://localhost:8000,http://127.0.0.1:8000",
    cast=Csv(),
)

# Fernet key used to encrypt tenant MySQL credentials stored in the central DB.
# NEVER expose this key or decrypted credentials in API responses, templates, or logs.
TENANT_DB_ENCRYPTION_KEY = config("TENANT_DB_ENCRYPTION_KEY", default="")

# Application classification for database routing
CENTRAL_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third-party central apps
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "drf_spectacular",
    # Central platform apps
    "apps.accounts",
    "apps.platform",
    "apps.tenants",
    "apps.billing",
]

TENANT_APPS = [
    "apps.employees",
    "apps.warehouses",
    "apps.inventory",
    "apps.suppliers",
    "apps.purchases",
    "apps.customers",
    "apps.sales",
    "apps.manufacturing",
    "apps.reports",
    "apps.notifications",
]

INSTALLED_APPS = CENTRAL_APPS + TENANT_APPS

# App labels mapped for TenantDatabaseRouter
CENTRAL_APP_LABELS = {
    "admin",
    "auth",
    "contenttypes",
    "sessions",
    "messages",
    "staticfiles",
    "token_blacklist",
    "accounts",
    "saas_platform",
    "tenants",
    "billing",
}

TENANT_APP_LABELS = {
    "employees",
    "warehouses",
    "inventory",
    "suppliers",
    "purchases",
    "customers",
    "sales",
    "manufacturing",
    "reports",
    "notifications",
}

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Resolves verified tenant context for session-authenticated web requests
    # and guarantees thread/contextvar cleanup after every request.
    "apps.tenants.middleware.TenantResolutionMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.tenants.context_processors.tenant_context_processor",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ------------------------------------------------------------------------------
# Databases — Central Platform MySQL DB (`default`)
# ------------------------------------------------------------------------------
CENTRAL_DB_NAME = config("CENTRAL_DB_NAME", default="inventorypro_central")
CENTRAL_DB_USER = config("CENTRAL_DB_USER", default="root")
CENTRAL_DB_PASSWORD = config("CENTRAL_DB_PASSWORD", default="")
CENTRAL_DB_HOST = config("CENTRAL_DB_HOST", default="127.0.0.1")
CENTRAL_DB_PORT = config("CENTRAL_DB_PORT", default="3306")

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": CENTRAL_DB_NAME,
        "USER": CENTRAL_DB_USER,
        "PASSWORD": CENTRAL_DB_PASSWORD,
        "HOST": CENTRAL_DB_HOST,
        "PORT": CENTRAL_DB_PORT,
        "ATOMIC_REQUESTS": False,
        "CONN_MAX_AGE": 60,
        "OPTIONS": {
            "charset": "utf8mb4",
            "init_command": "SET sql_mode='STRICT_TRANS_TABLES'",
        },
    }
}

DATABASE_ROUTERS = ["apps.tenants.router.TenantDatabaseRouter"]

# Tenant MySQL Provisioning settings
TENANT_PROVISION_DB_USER = config("TENANT_PROVISION_DB_USER", default=CENTRAL_DB_USER)
TENANT_PROVISION_DB_PASSWORD = config("TENANT_PROVISION_DB_PASSWORD", default=CENTRAL_DB_PASSWORD)
TENANT_PROVISION_DB_HOST = config("TENANT_PROVISION_DB_HOST", default=CENTRAL_DB_HOST)
TENANT_PROVISION_DB_PORT = config("TENANT_PROVISION_DB_PORT", default=CENTRAL_DB_PORT)
TENANT_DB_PREFIX = config("TENANT_DB_PREFIX", default="erp_tenant_")
TENANT_CREATE_MYSQL_USER = config("TENANT_CREATE_MYSQL_USER", default=False, cast=bool)
TENANT_MYSQL_USER_HOST = config("TENANT_MYSQL_USER_HOST", default="localhost")
TENANT_DB_CONN_MAX_AGE = config("TENANT_DB_CONN_MAX_AGE", default=60, cast=int)

# Custom User Model (stored exclusively in central `default` database)
AUTH_USER_MODEL = "accounts.User"

LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/dashboard/"
LOGOUT_REDIRECT_URL = "/login/"

# Password Hashing & Validation
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Internationalization
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# Static & Media Files
STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ------------------------------------------------------------------------------
# Django REST Framework
# ------------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.accounts.authentication.TenantJWTAuthentication",
        "rest_framework.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "60/minute",
        "user": "300/minute",
        "auth": "15/minute",
        "register": "10/minute",
    },
    "EXCEPTION_HANDLER": "apps.tenants.exceptions.api_exception_handler",
    # Prevent DRF from hijacking `?format=csv|xlsx|pdf` on report export endpoints
    "URL_FORMAT_OVERRIDE": None,
}

# ------------------------------------------------------------------------------
# Simple JWT Configuration
# ------------------------------------------------------------------------------
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(
        minutes=config("JWT_ACCESS_TOKEN_LIFETIME_MINUTES", default=30, cast=int)
    ),
    "REFRESH_TOKEN_LIFETIME": timedelta(
        days=config("JWT_REFRESH_TOKEN_LIFETIME_DAYS", default=7, cast=int)
    ),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "ALGORITHM": "HS256",
    "SIGNING_KEY": SECRET_KEY,
    "AUTH_HEADER_TYPES": ("Bearer",),
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
}

# ------------------------------------------------------------------------------
# OpenAPI / Swagger Documentation (drf-spectacular)
# ------------------------------------------------------------------------------
SPECTACULAR_SETTINGS = {
    "TITLE": "Inventra API",
    "DESCRIPTION": (
        "Commercial-grade Multi-Tenant SaaS ERP platform with separate MySQL "
        "databases per company. Authenticate using JWT tokens scoped to a "
        "verified company membership."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "SECURITY": [{"bearerAuth": []}],
}

# ------------------------------------------------------------------------------
# Email & Site Settings
# ------------------------------------------------------------------------------
EMAIL_BACKEND = config(
    "EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend"
)
DEFAULT_FROM_EMAIL = config("DEFAULT_FROM_EMAIL", default="noreply@inventorypro.local")
SITE_URL = config("SITE_URL", default="http://127.0.0.1:8000")

EMAIL_VERIFICATION_EXPIRY_HOURS = 48
PASSWORD_RESET_EXPIRY_HOURS = 2
EMPLOYEE_INVITATION_EXPIRY_DAYS = 7

# Public Registration (set False on public demo deployments to prevent unbounded DB creation)
PUBLIC_REGISTRATION_ENABLED = config("PUBLIC_REGISTRATION_ENABLED", default=True, cast=bool)

# Session Security
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 60 * 60 * 12  # 12 hours
X_FRAME_OPTIONS = "DENY"

# ------------------------------------------------------------------------------
# Celery & Redis (Background Tasks)
# ------------------------------------------------------------------------------
REDIS_URL = config("REDIS_URL", default="redis://127.0.0.1:6379/0")
CELERY_BROKER_URL = config("CELERY_BROKER_URL", default=REDIS_URL)
CELERY_RESULT_BACKEND = config("CELERY_RESULT_BACKEND", default="redis://127.0.0.1:6379/1")
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_TRACK_STARTED = True
CELERY_TASK_ALWAYS_EAGER = config("CELERY_TASK_ALWAYS_EAGER", default=DEBUG, cast=bool)

# ------------------------------------------------------------------------------
# Razorpay SaaS Subscription Billing
# Leave blank in local dev to activate safe HMAC-verified dev mode.
# ------------------------------------------------------------------------------
RAZORPAY_KEY_ID = config("RAZORPAY_KEY_ID", default="")
RAZORPAY_KEY_SECRET = config("RAZORPAY_KEY_SECRET", default="")
RAZORPAY_WEBHOOK_SECRET = config("RAZORPAY_WEBHOOK_SECRET", default="")

# Logging
LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "[{asctime}] {levelname} {name}: {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
        "file": {
            "class": "logging.handlers.RotatingFileHandler",
            "filename": LOG_DIR / "inventorypro.log",
            "maxBytes": 10 * 1024 * 1024,
            "backupCount": 5,
            "formatter": "verbose",
        },
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": "INFO",
        },
        "inventorypro": {
            "handlers": ["console", "file"],
            "level": "INFO",
            "propagate": False,
        },
    },
}
