from django.urls import path

from .views import NotificationListAPIView, NotificationMarkReadAPIView

app_name = "notifications"

urlpatterns = [
    path("", NotificationListAPIView.as_view(), name="list"),
    path("<uuid:pk>/read/", NotificationMarkReadAPIView.as_view(), name="mark-read"),
]
