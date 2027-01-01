import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.employees.models import Employee
from apps.tenants.context import get_current_tenant
from apps.tenants.middleware import get_client_ip, record_cross_tenant_block
from apps.tenants.models import Company, CompanyMembership
from apps.tenants.provisioning import provision_company_tenant

from .models import (
    EmailVerificationToken,
    LoginActivity,
    PasswordResetToken,
    User,
    hash_token,
)
from .serializers import (
    CompanyRegistrationSerializer,
    CompanySummarySerializer,
    EmailVerificationSerializer,
    LoginActivitySerializer,
    LoginSerializer,
    LogoutSerializer,
    MembershipSummarySerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    SwitchCompanySerializer,
    TokenRefreshWithTenantSerializer,
    UserSummarySerializer,
)
from .tokens import build_tenant_tokens

logger = logging.getLogger("inventorypro.accounts")


def _send_verification_email(user: User, raw_token: str) -> None:
    link = f"{settings.SITE_URL}/verify-email/?token={raw_token}"
    try:
        send_mail(
            subject="Verify your Inventra account",
            message=(
                f"Hello {user.full_name},\n\n"
                f"Please verify your email address by visiting:\n{link}\n\n"
                f"If you did not register this account, please ignore this message."
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=True,
        )
    except Exception:
        logger.warning("Failed to dispatch verification email for user %s", user.id)


def _send_password_reset_email(user: User, raw_token: str) -> None:
    link = f"{settings.SITE_URL}/reset-password/?token={raw_token}"
    try:
        send_mail(
            subject="Reset your Inventra password",
            message=(
                f"Hello {user.full_name},\n\n"
                f"Reset your password using the link below:\n{link}\n\n"
                f"This link expires shortly. If you didn't request this, ignore this email."
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[user.email],
            fail_silently=True,
        )
    except Exception:
        logger.warning("Failed to dispatch password reset email for user %s", user.id)


class CompanyRegisterAPIView(APIView):
    """Register a new global User + Company and provision its isolated MySQL DB."""

    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "register"
    serializer_class = CompanyRegistrationSerializer

    def post(self, request):
        if not getattr(settings, "PUBLIC_REGISTRATION_ENABLED", True):
            return Response(
                {"detail": "Public company registration is disabled on this deployment."},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = CompanyRegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        ip = get_client_ip(request)

        with transaction.atomic(using="default"):
            user = User.objects.create_user(
                email=data["email"],
                password=data["password"],
                full_name=data["full_name"],
                phone=data["phone"],
            )
            _, raw_verify_token = EmailVerificationToken.issue(user)

        try:
            company, _tenant_db, membership = provision_company_tenant(
                owner=user,
                company_name=data["company_name"],
                company_email=data["company_email"],
                legal_name=data["legal_name"],
                phone=data["company_phone"],
                address=data["address"],
                tax_id=data["tax_id"],
                currency=data["currency"],
                company_timezone=data["timezone"],
                ip_address=ip,
            )
        except Exception as exc:
            # Preserve Company/TenantDatabase failure audit trail; deactivate orphan user
            user.is_active = False
            user.save(using="default", update_fields=["is_active", "updated_at"])
            return Response(
                {
                    "success": False,
                    "error": {"detail": str(exc)},
                    "status_code": 500,
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        _send_verification_email(user, raw_verify_token)

        tokens = build_tenant_tokens(user=user, company=company)
        LoginActivity.objects.using("default").create(
            user=user,
            email_attempted=user.email,
            company_id=company.id,
            ip_address=ip,
            user_agent=(request.META.get("HTTP_USER_AGENT") or "")[:512],
            status=LoginActivity.Status.SUCCESS,
            reason="Company registration completed",
        )

        return Response(
            {
                "success": True,
                "message": "Company registered and isolated workspace database provisioned.",
                "user": UserSummarySerializer(user).data,
                "company": CompanySummarySerializer(company).data,
                "membership": MembershipSummarySerializer(membership).data,
                "tokens": tokens,
            },
            status=status.HTTP_201_CREATED,
        )


class LoginAPIView(APIView):
    """Authenticate a user and issue tenant-scoped JWT tokens."""

    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"
    serializer_class = LoginSerializer

    def post(self, request):
        ip = get_client_ip(request)
        ua = (request.META.get("HTTP_USER_AGENT") or "")[:512]
        attempted_email = (request.data.get("email") or "").strip().lower()

        serializer = LoginSerializer(data=request.data)
        if not serializer.is_valid():
            LoginActivity.objects.using("default").create(
                email_attempted=attempted_email or "unknown",
                ip_address=ip,
                user_agent=ua,
                status=LoginActivity.Status.FAILED,
                reason="Invalid credentials",
            )
            return Response(
                {
                    "success": False,
                    "error": serializer.errors,
                    "status_code": 401,
                },
                status=status.HTTP_401_UNAUTHORIZED,
            )

        user = serializer.validated_data["user"]
        company_slug = serializer.validated_data.get("company_slug")

        memberships_qs = (
            CompanyMembership.objects.using("default")
            .select_related("company")
            .filter(
                user=user,
                status=CompanyMembership.Status.ACTIVE,
                company__status=Company.Status.ACTIVE,
                company__is_active=True,
            )
            .order_by("-is_default", "joined_at")
        )

        selected_membership = None
        if company_slug:
            selected_membership = memberships_qs.filter(company__slug=company_slug).first()
            if selected_membership is None:
                record_cross_tenant_block(request, user, company_slug, None)
                return Response(
                    {
                        "success": False,
                        "error": {"detail": "You do not have active access to that company."},
                        "status_code": 403,
                    },
                    status=status.HTTP_403_FORBIDDEN,
                )
        else:
            selected_membership = memberships_qs.first()

        active_company = selected_membership.company if selected_membership else None
        if active_company is None and not user.is_superuser:
            LoginActivity.objects.using("default").create(
                user=user,
                email_attempted=user.email,
                ip_address=ip,
                user_agent=ua,
                status=LoginActivity.Status.FAILED,
                reason="No active company membership",
            )
            return Response(
                {
                    "success": False,
                    "error": {"detail": "No active company workspace found for this account."},
                    "status_code": 403,
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        tokens = build_tenant_tokens(user=user, company=active_company)
        LoginActivity.objects.using("default").create(
            user=user,
            email_attempted=user.email,
            company_id=active_company.id if active_company else None,
            ip_address=ip,
            user_agent=ua,
            status=LoginActivity.Status.SUCCESS,
            reason="Login succeeded",
        )

        return Response(
            {
                "success": True,
                "user": UserSummarySerializer(user).data,
                "active_company": CompanySummarySerializer(active_company).data if active_company else None,
                "memberships": MembershipSummarySerializer(memberships_qs, many=True).data,
                "tokens": tokens,
            }
        )


class TenantTokenRefreshAPIView(APIView):
    """Refresh JWT tokens while re-verifying active membership in central DB."""

    permission_classes = [permissions.AllowAny]
    serializer_class = TokenRefreshWithTenantSerializer

    def post(self, request):
        serializer = TokenRefreshWithTenantSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        raw_refresh = serializer.validated_data["refresh"]

        try:
            old_refresh = RefreshToken(raw_refresh)
            user_id = old_refresh.get("user_id")
            company_id = old_refresh.get("company_id")
            user = User.objects.using("default").get(id=user_id, is_active=True)

            company = None
            if company_id:
                membership = (
                    CompanyMembership.objects.using("default")
                    .select_related("company")
                    .filter(
                        user=user,
                        company_id=company_id,
                        status=CompanyMembership.Status.ACTIVE,
                        company__status=Company.Status.ACTIVE,
                        company__is_active=True,
                    )
                    .first()
                )
                if membership is None:
                    return Response(
                        {
                            "success": False,
                            "error": {"detail": "Company membership is no longer active."},
                            "status_code": 403,
                        },
                        status=status.HTTP_403_FORBIDDEN,
                    )
                company = membership.company

            # Rotate: blacklist old refresh token and issue a fresh pair
            old_refresh.blacklist()
            tokens = build_tenant_tokens(user=user, company=company)
            return Response({"success": True, "tokens": tokens})
        except (TokenError, User.DoesNotExist):
            return Response(
                {
                    "success": False,
                    "error": {"detail": "Invalid or expired refresh token."},
                    "status_code": 401,
                },
                status=status.HTTP_401_UNAUTHORIZED,
            )


class LogoutAPIView(APIView):
    """Blacklist the refresh token and log the logout event."""

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = LogoutSerializer

    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            token = RefreshToken(serializer.validated_data["refresh"])
            token.blacklist()
        except TokenError:
            pass

        company = getattr(request, "tenant_company", None)
        LoginActivity.objects.using("default").create(
            user=request.user,
            email_attempted=request.user.email,
            company_id=company.id if company else None,
            ip_address=get_client_ip(request),
            user_agent=(request.META.get("HTTP_USER_AGENT") or "")[:512],
            status=LoginActivity.Status.LOGOUT,
            reason="User logged out",
        )
        return Response({"success": True, "message": "Logged out successfully."})


class MeAPIView(APIView):
    """Return authenticated user profile, active company, memberships, and tenant employee info."""

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = UserSummarySerializer

    def get(self, request):
        memberships = (
            CompanyMembership.objects.using("default")
            .select_related("company")
            .filter(
                user=request.user,
                status=CompanyMembership.Status.ACTIVE,
                company__status=Company.Status.ACTIVE,
                company__is_active=True,
            )
            .order_by("-is_default", "joined_at")
        )

        employee_data = None
        if get_current_tenant() is not None:
            emp = (
                Employee.objects.select_related("role")
                .prefetch_related("role__permissions")
                .filter(central_user_id=request.user.id)
                .first()
            )
            if emp:
                employee_data = {
                    "id": str(emp.id),
                    "employee_code": emp.employee_code,
                    "full_name": emp.full_name,
                    "job_title": emp.job_title,
                    "department": emp.department,
                    "is_owner": emp.is_owner,
                    "role": emp.role.name if emp.role else None,
                    "permissions": sorted(
                        emp.role.permissions.values_list("codename", flat=True)
                    )
                    if emp.role
                    else [],
                }

        active_company = getattr(request, "tenant_company", None)
        return Response(
            {
                "success": True,
                "user": UserSummarySerializer(request.user).data,
                "active_company": CompanySummarySerializer(active_company).data
                if active_company
                else None,
                "employee_profile": employee_data,
                "memberships": MembershipSummarySerializer(memberships, many=True).data,
            }
        )


class SwitchCompanyAPIView(APIView):
    """Switch active workspace to another company where the user has verified membership."""

    permission_classes = [permissions.IsAuthenticated]
    serializer_class = SwitchCompanySerializer

    def post(self, request):
        serializer = SwitchCompanySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        target_company_id = serializer.validated_data["company_id"]

        membership = (
            CompanyMembership.objects.using("default")
            .select_related("company")
            .filter(
                user=request.user,
                company_id=target_company_id,
                status=CompanyMembership.Status.ACTIVE,
                company__status=Company.Status.ACTIVE,
                company__is_active=True,
            )
            .first()
        )
        if membership is None:
            record_cross_tenant_block(request, request.user, str(target_company_id), None)
            return Response(
                {
                    "success": False,
                    "error": {"detail": "Access denied: you are not an active member of this company."},
                    "status_code": 403,
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        tokens = build_tenant_tokens(user=request.user, company=membership.company)
        LoginActivity.objects.using("default").create(
            user=request.user,
            email_attempted=request.user.email,
            company_id=membership.company.id,
            ip_address=get_client_ip(request),
            user_agent=(request.META.get("HTTP_USER_AGENT") or "")[:512],
            status=LoginActivity.Status.SWITCHED,
            reason=f"Switched to {membership.company.tenant_code}",
        )
        return Response(
            {
                "success": True,
                "active_company": CompanySummarySerializer(membership.company).data,
                "tokens": tokens,
            }
        )


class VerifyEmailAPIView(APIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = EmailVerificationSerializer

    def post(self, request):
        serializer = EmailVerificationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        digest = hash_token(serializer.validated_data["token"])
        record = (
            EmailVerificationToken.objects.using("default")
            .select_related("user")
            .filter(token_hash=digest)
            .first()
        )
        if record is None or not record.is_valid:
            return Response(
                {
                    "success": False,
                    "error": {"detail": "Invalid or expired verification token."},
                    "status_code": 400,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        record.used_at = timezone.now()
        record.save(using="default", update_fields=["used_at"])
        record.user.is_verified = True
        record.user.save(using="default", update_fields=["is_verified", "updated_at"])
        return Response({"success": True, "message": "Email verified successfully."})


class PasswordResetRequestAPIView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"
    serializer_class = PasswordResetRequestSerializer

    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"].strip().lower()
        user = User.objects.using("default").filter(email=email, is_active=True).first()
        if user:
            _, raw_token = PasswordResetToken.issue(user)
            _send_password_reset_email(user, raw_token)
        # Always return generic success to prevent email enumeration
        return Response(
            {
                "success": True,
                "message": "If that account exists, password reset instructions have been sent.",
            }
        )


class PasswordResetConfirmAPIView(APIView):
    permission_classes = [permissions.AllowAny]
    serializer_class = PasswordResetConfirmSerializer

    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        digest = hash_token(serializer.validated_data["token"])
        record = (
            PasswordResetToken.objects.using("default")
            .select_related("user")
            .filter(token_hash=digest)
            .first()
        )
        if record is None or not record.is_valid:
            return Response(
                {
                    "success": False,
                    "error": {"detail": "Invalid or expired reset token."},
                    "status_code": 400,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        record.used_at = timezone.now()
        record.save(using="default", update_fields=["used_at"])
        record.user.set_password(serializer.validated_data["new_password"])
        record.user.save(using="default", update_fields=["password", "updated_at"])
        return Response({"success": True, "message": "Password reset successfully."})


class LoginActivityListAPIView(generics.ListAPIView):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = LoginActivitySerializer

    def get_queryset(self):
        return LoginActivity.objects.using("default").filter(user=self.request.user)[:50]
