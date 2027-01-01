"""Root URL configuration for InventoryPro ERP."""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.billing.web_views import billing_page_view, notifications_page_view
from apps.employees.web_views import employees_page_view
from apps.inventory.web_views import (
    company_settings_page_view,
    inventory_page_view,
    products_page_view,
    transfers_page_view,
    warehouses_page_view,
)
from apps.manufacturing.web_views import (
    analytics_page_view,
    manufacturing_page_view,
    reports_page_view,
)
from apps.sales.web_views import (
    customers_page_view,
    invoice_pdf_view,
    invoice_preview_view,
    invoices_page_view,
    purchases_page_view,
    sales_page_view,
    suppliers_page_view,
)
from apps.tenants.web_views import (
    company_dashboard_view,
    home_redirect_view,
    login_page_view,
    logout_page_view,
    platform_dashboard_view,
    register_page_view,
    switch_company_web_view,
)

urlpatterns = [
    # Django Admin (Central Platform DB)
    path("admin/", admin.site.urls),
    # Web UI Routes
    path("", home_redirect_view, name="home"),
    path("login/", login_page_view, name="login"),
    path("register/", register_page_view, name="register"),
    path("logout/", logout_page_view, name="logout"),
    path("dashboard/", company_dashboard_view, name="dashboard"),
    path("products/", products_page_view, name="products-page"),
    path("warehouses/", warehouses_page_view, name="warehouses-page"),
    path("inventory/", inventory_page_view, name="inventory-page"),
    path("transfers/", transfers_page_view, name="transfers-page"),
    path("suppliers/", suppliers_page_view, name="suppliers-page"),
    path("purchases/", purchases_page_view, name="purchases-page"),
    path("customers/", customers_page_view, name="customers-page"),
    path("sales/", sales_page_view, name="sales-page"),
    path("invoices/", invoices_page_view, name="invoices-page"),
    path("invoices/<uuid:invoice_id>/preview/", invoice_preview_view, name="invoice-preview"),
    path("invoices/<uuid:invoice_id>/pdf/", invoice_pdf_view, name="invoice-pdf"),
    path("manufacturing/", manufacturing_page_view, name="manufacturing-page"),
    path("analytics/", analytics_page_view, name="analytics-page"),
    path("reports/", reports_page_view, name="reports-page"),
    path("billing/", billing_page_view, name="billing-page"),
    path("employees/", employees_page_view, name="employees-page"),
    path("notifications/", notifications_page_view, name="notifications-page"),
    path("settings/", company_settings_page_view, name="settings-page"),
    path("switch-company/", switch_company_web_view, name="switch-company"),
    path("platform/", platform_dashboard_view, name="platform-dashboard"),
    # OpenAPI / Swagger Documentation
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    # REST API v1
    path("api/v1/auth/", include("apps.accounts.urls")),
    path("api/v1/tenants/", include("apps.tenants.urls")),
    path("api/v1/employees/", include("apps.employees.urls")),
    path("api/v1/warehouses/", include("apps.warehouses.urls")),
    path("api/v1/inventory/", include("apps.inventory.urls")),
    path("api/v1/suppliers/", include("apps.suppliers.urls")),
    path("api/v1/purchases/", include("apps.purchases.urls")),
    path("api/v1/customers/", include("apps.customers.urls")),
    path("api/v1/sales/", include("apps.sales.urls")),
    path("api/v1/manufacturing/", include("apps.manufacturing.urls")),
    path("api/v1/analytics/", include("apps.analytics.urls")),
    path("api/v1/reports/", include("apps.reports.urls")),
    path("api/v1/billing/", include("apps.billing.urls")),
    path("api/v1/notifications/", include("apps.notifications.urls")),
    path("api/v1/platform/", include("apps.platform.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
