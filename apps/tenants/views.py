from rest_framework.response import Response
from rest_framework.views import APIView

from .permissions import HasVerifiedTenant
from .serializers import TenantCompanyDetailSerializer


class CurrentCompanyAPIView(APIView):
    """Return metadata for the authenticated user's verified active company."""

    permission_classes = [HasVerifiedTenant]
    serializer_class = TenantCompanyDetailSerializer

    def get(self, request):
        company = request.tenant_company
        return Response(
            {
                "success": True,
                "company": TenantCompanyDetailSerializer(company).data,
                "membership": {
                    "is_owner": request.tenant_membership.is_owner,
                    "role_name": request.tenant_membership.role_name,
                    "status": request.tenant_membership.status,
                },
            }
        )
