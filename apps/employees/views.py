from django.db import transaction
from rest_framework import generics, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.tenants.middleware import get_client_ip
from apps.tenants.models import CompanyMembership
from apps.tenants.permissions import HasVerifiedTenant, require_tenant_permission

from .models import CompanySettings, Employee, EmployeeInvitation, Permission, Role, TenantAuditLog
from .serializers import (
    CompanySettingsSerializer,
    EmployeeCreateSerializer,
    EmployeeInvitationSerializer,
    EmployeeSerializer,
    PermissionSerializer,
    RoleSerializer,
    TenantAuditLogSerializer,
)


class PermissionListAPIView(generics.ListAPIView):
    permission_classes = [HasVerifiedTenant]
    serializer_class = PermissionSerializer
    queryset = Permission.objects.all()
    pagination_class = None


class RoleViewSet(viewsets.ModelViewSet):
    serializer_class = RoleSerializer
    queryset = Role.objects.prefetch_related("permissions").all()

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [HasVerifiedTenant()]
        return [require_tenant_permission("roles.manage")()]

    def perform_destroy(self, instance):
        if instance.is_system:
            from rest_framework.exceptions import ValidationError

            raise ValidationError("System default roles cannot be deleted.")
        instance.delete()


class EmployeeViewSet(viewsets.ModelViewSet):
    serializer_class = EmployeeSerializer
    queryset = Employee.objects.select_related("role").all()

    def get_permissions(self):
        if self.action in ("list", "retrieve"):
            return [require_tenant_permission("employees.view")()]
        if self.action == "create":
            return [require_tenant_permission("employees.create")()]
        if self.action in ("activate", "deactivate"):
            return [require_tenant_permission("employees.deactivate")()]
        return [require_tenant_permission("employees.update")()]

    def create(self, request, *args, **kwargs):
        from apps.billing.enforcement import check_plan_quota

        serializer = EmployeeCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        email = data["email"].strip().lower()
        company = request.tenant_company

        allowed, limit = check_plan_quota(
            company, "max_employees", Employee.objects.filter(is_active=True).count()
        )
        if not allowed:
            return Response(
                {
                    "success": False,
                    "error": {
                        "detail": f"Employee limit reached ({limit}) for your current plan. Upgrade to add more employees."
                    },
                    "status_code": 403,
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        if Employee.objects.filter(email=email).exists():
            return Response(
                {
                    "success": False,
                    "error": {"email": ["An employee with this email already exists in this company."]},
                    "status_code": 400,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic(using="default"):
            user = User.objects.using("default").filter(email=email).first()
            if user is None:
                user = User.objects.create_user(
                    email=email,
                    password=data.get("password"),
                    full_name=data["full_name"],
                    phone=data["phone"],
                )
            CompanyMembership.objects.using("default").update_or_create(
                user=user,
                company=company,
                defaults={
                    "role_name": data["role"].name,
                    "status": CompanyMembership.Status.ACTIVE,
                    "is_owner": False,
                },
            )

        count = Employee.objects.count() + 1
        emp_code = data["employee_code"] or f"EMP-{count:04d}"
        employee = Employee.objects.create(
            central_user_id=user.id,
            employee_code=emp_code,
            email=email,
            full_name=data["full_name"],
            phone=data["phone"],
            job_title=data["job_title"],
            department=data["department"],
            role=data["role"],
            is_owner=False,
            is_active=True,
        )

        TenantAuditLog.objects.create(
            actor_user_id=request.user.id,
            actor_email=request.user.email,
            action="employee.created",
            resource_type="Employee",
            resource_id=str(employee.id),
            ip_address=get_client_ip(request),
            metadata={"email": email, "role": data["role"].name},
        )
        return Response(EmployeeSerializer(employee).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def deactivate(self, request, pk=None):
        employee = self.get_object()
        if employee.is_owner:
            return Response(
                {"success": False, "error": {"detail": "Company owner cannot be deactivated."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        employee.is_active = False
        employee.save(update_fields=["is_active", "updated_at"])
        CompanyMembership.objects.using("default").filter(
            user_id=employee.central_user_id, company=request.tenant_company
        ).update(status=CompanyMembership.Status.SUSPENDED)
        TenantAuditLog.objects.create(
            actor_user_id=request.user.id,
            actor_email=request.user.email,
            action="employee.deactivated",
            resource_type="Employee",
            resource_id=str(employee.id),
            ip_address=get_client_ip(request),
        )
        return Response({"success": True, "employee": EmployeeSerializer(employee).data})

    @action(detail=True, methods=["post"])
    def activate(self, request, pk=None):
        employee = self.get_object()
        employee.is_active = True
        employee.save(update_fields=["is_active", "updated_at"])
        CompanyMembership.objects.using("default").filter(
            user_id=employee.central_user_id, company=request.tenant_company
        ).update(status=CompanyMembership.Status.ACTIVE)
        TenantAuditLog.objects.create(
            actor_user_id=request.user.id,
            actor_email=request.user.email,
            action="employee.activated",
            resource_type="Employee",
            resource_id=str(employee.id),
            ip_address=get_client_ip(request),
        )
        return Response({"success": True, "employee": EmployeeSerializer(employee).data})


class EmployeeInvitationViewSet(viewsets.ModelViewSet):
    serializer_class = EmployeeInvitationSerializer
    queryset = EmployeeInvitation.objects.select_related("role").all()
    permission_classes = [require_tenant_permission("employees.create")]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        invite, _raw_token = EmployeeInvitation.issue(
            email=serializer.validated_data["email"],
            full_name=serializer.validated_data.get("full_name", ""),
            role=serializer.validated_data["role"],
            invited_by_user_id=request.user.id,
        )
        return Response(
            EmployeeInvitationSerializer(invite).data,
            status=status.HTTP_201_CREATED,
        )


class CompanySettingsAPIView(APIView):
    serializer_class = CompanySettingsSerializer

    def get_permissions(self):
        if self.request.method == "GET":
            return [HasVerifiedTenant()]
        return [require_tenant_permission("settings.manage")()]

    def get(self, request):
        settings_obj = CompanySettings.objects.first()
        return Response(CompanySettingsSerializer(settings_obj).data if settings_obj else {})

    def patch(self, request):
        settings_obj = CompanySettings.objects.first()
        serializer = CompanySettingsSerializer(settings_obj, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        TenantAuditLog.objects.create(
            actor_user_id=request.user.id,
            actor_email=request.user.email,
            action="settings.updated",
            resource_type="CompanySettings",
            resource_id=str(settings_obj.id),
            ip_address=get_client_ip(request),
            metadata={"fields": list(serializer.validated_data.keys())},
        )
        return Response(serializer.data)


class TenantAuditLogListAPIView(generics.ListAPIView):
    permission_classes = [require_tenant_permission("audit.view")]
    serializer_class = TenantAuditLogSerializer
    queryset = TenantAuditLog.objects.all()
