from django.db.models import Q
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import generics
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.tenants.permissions import HasVerifiedTenant

from .models import Notification
from .serializers import NotificationSerializer


class NotificationListAPIView(generics.ListAPIView):
    permission_classes = [HasVerifiedTenant]
    serializer_class = NotificationSerializer

    def get_queryset(self):
        return Notification.objects.filter(
            Q(recipient_user_id__isnull=True) | Q(recipient_user_id=self.request.user.id)
        )


class NotificationMarkReadAPIView(APIView):
    permission_classes = [HasVerifiedTenant]

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    def post(self, request, pk):
        notif = Notification.objects.filter(
            Q(id=pk) & (Q(recipient_user_id__isnull=True) | Q(recipient_user_id=request.user.id))
        ).first()
        if notif is None:
            return Response({"success": False, "error": {"detail": "Not found."}}, status=404)
        notif.is_read = True
        notif.read_at = timezone.now()
        notif.save(update_fields=["is_read", "read_at"])
        return Response({"success": True})
