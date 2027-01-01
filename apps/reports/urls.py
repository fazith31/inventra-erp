from django.urls import path

from .views import ReportExportAPIView

app_name = "reports"

urlpatterns = [
    path("export/<str:report_type>/", ReportExportAPIView.as_view(), name="export"),
]
