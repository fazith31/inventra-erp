from django.urls import path

from .views import CurrentCompanyAPIView

app_name = "tenants"

urlpatterns = [
    path("current/", CurrentCompanyAPIView.as_view(), name="current-company"),
]
