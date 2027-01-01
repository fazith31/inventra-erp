from django.urls import path

from .views import (
    CompanyRegisterAPIView,
    LoginActivityListAPIView,
    LoginAPIView,
    LogoutAPIView,
    MeAPIView,
    PasswordResetConfirmAPIView,
    PasswordResetRequestAPIView,
    SwitchCompanyAPIView,
    TenantTokenRefreshAPIView,
    VerifyEmailAPIView,
)

app_name = "accounts"

urlpatterns = [
    path("register/", CompanyRegisterAPIView.as_view(), name="register"),
    path("login/", LoginAPIView.as_view(), name="login"),
    path("logout/", LogoutAPIView.as_view(), name="logout"),
    path("token/refresh/", TenantTokenRefreshAPIView.as_view(), name="token-refresh"),
    path("me/", MeAPIView.as_view(), name="me"),
    path("switch-company/", SwitchCompanyAPIView.as_view(), name="switch-company"),
    path("verify-email/", VerifyEmailAPIView.as_view(), name="verify-email"),
    path("password-reset/", PasswordResetRequestAPIView.as_view(), name="password-reset"),
    path(
        "password-reset/confirm/",
        PasswordResetConfirmAPIView.as_view(),
        name="password-reset-confirm",
    ),
    path("login-activity/", LoginActivityListAPIView.as_view(), name="login-activity"),
]
