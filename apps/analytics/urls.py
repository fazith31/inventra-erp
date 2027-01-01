from django.urls import path

from .views import AnalyticsDashboardAPIView

app_name = "analytics"

urlpatterns = [
    path("dashboard/", AnalyticsDashboardAPIView.as_view(), name="dashboard"),
]
