"""Session-authenticated web UI views for Phase 1 (SaaS Foundation)."""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render

from apps.accounts.models import EmailVerificationToken, LoginActivity, User
from apps.employees.models import CompanySettings, Employee, Role, TenantAuditLog
from apps.platform.models import PlatformAuditLog

from .middleware import get_client_ip, record_cross_tenant_block
from .models import Company, CompanyMembership
from .provisioning import provision_company_tenant


def home_redirect_view(request):
    if request.user.is_authenticated:
        if request.user.is_superuser and not request.session.get("active_company_id"):
            return redirect("platform-dashboard")
        return redirect("dashboard")
    return redirect("login")


def login_page_view(request):
    if request.user.is_authenticated:
        return redirect("home")

    registration_enabled = getattr(settings, "PUBLIC_REGISTRATION_ENABLED", True)
    if request.method == "POST":
        email = (request.POST.get("email") or "").strip().lower()
        password = request.POST.get("password") or ""
        ip = get_client_ip(request)
        ua = (request.META.get("HTTP_USER_AGENT") or "")[:512]

        user = authenticate(request, username=email, password=password)
        if user is None or not user.is_active:
            LoginActivity.objects.using("default").create(
                email_attempted=email or "unknown",
                ip_address=ip,
                user_agent=ua,
                status=LoginActivity.Status.FAILED,
                reason="Web login failed",
            )
            messages.error(request, "Invalid email or password.")
            return render(
                request,
                "authentication/login.html",
                {"email": email, "registration_enabled": registration_enabled},
            )

        login(request, user)
        membership = (
            CompanyMembership.objects.using("default")
            .select_related("company")
            .filter(
                user=user,
                status=CompanyMembership.Status.ACTIVE,
                company__status=Company.Status.ACTIVE,
                company__is_active=True,
            )
            .order_by("-is_default", "joined_at")
            .first()
        )
        if membership:
            request.session["active_company_id"] = str(membership.company.id)
            LoginActivity.objects.using("default").create(
                user=user,
                email_attempted=user.email,
                company_id=membership.company.id,
                ip_address=ip,
                user_agent=ua,
                status=LoginActivity.Status.SUCCESS,
                reason="Web login succeeded",
            )
            return redirect("dashboard")

        if user.is_superuser:
            return redirect("platform-dashboard")

        logout(request)
        messages.error(request, "No active company workspace is assigned to this account.")

    return render(
        request,
        "authentication/login.html",
        {"registration_enabled": registration_enabled},
    )


def register_page_view(request):
    if request.user.is_authenticated:
        return redirect("home")

    registration_enabled = getattr(settings, "PUBLIC_REGISTRATION_ENABLED", True)
    if not registration_enabled:
        if request.method == "POST":
            messages.warning(
                request,
                "Public company registration is disabled on this deployment. Please sign in with your workspace account.",
            )
            return render(
                request,
                "authentication/register.html",
                {"registration_enabled": False},
                status=403,
            )
        return render(
            request,
            "authentication/register.html",
            {"registration_enabled": False},
        )

    form_data = {}
    if request.method == "POST":
        form_data = {
            "full_name": (request.POST.get("full_name") or "").strip(),
            "email": (request.POST.get("email") or "").strip().lower(),
            "phone": (request.POST.get("phone") or "").strip(),
            "company_name": (request.POST.get("company_name") or "").strip(),
            "company_email": (request.POST.get("company_email") or "").strip().lower(),
            "currency": (request.POST.get("currency") or "INR").strip().upper(),
            "timezone": (request.POST.get("timezone") or "Asia/Kolkata").strip(),
            "tax_id": (request.POST.get("tax_id") or "").strip(),
            "address": (request.POST.get("address") or "").strip(),
        }
        password = request.POST.get("password") or ""
        password_confirm = request.POST.get("password_confirm") or ""

        if not form_data["full_name"] or not form_data["email"] or not form_data["company_name"]:
            messages.error(request, "Full name, email, and company name are required.")
        elif len(password) < 8:
            messages.error(request, "Password must be at least 8 characters long.")
        elif password != password_confirm:
            messages.error(request, "Passwords do not match.")
        elif User.objects.using("default").filter(email=form_data["email"]).exists():
            messages.error(request, "An account with this email already exists.")
        else:
            with transaction.atomic(using="default"):
                user = User.objects.create_user(
                    email=form_data["email"],
                    password=password,
                    full_name=form_data["full_name"],
                    phone=form_data["phone"],
                )
                EmailVerificationToken.issue(user)
            try:
                company, _tenant_db, _membership = provision_company_tenant(
                    owner=user,
                    company_name=form_data["company_name"],
                    company_email=form_data["company_email"] or form_data["email"],
                    phone=form_data["phone"],
                    address=form_data["address"],
                    tax_id=form_data["tax_id"],
                    currency=form_data["currency"],
                    company_timezone=form_data["timezone"],
                    ip_address=get_client_ip(request),
                )
            except Exception:
                user.is_active = False
                user.save(using="default", update_fields=["is_active", "updated_at"])
                messages.error(
                    request,
                    "Could not provision your company database right now. Please check server logs.",
                )
                return render(
                    request,
                    "authentication/register.html",
                    {"form": form_data, "registration_enabled": True},
                )

            login(request, user)
            request.session["active_company_id"] = str(company.id)
            messages.success(
                request,
                f"Workspace '{company.name}' provisioned cleanly with its own isolated database.",
            )
            return redirect("dashboard")

    return render(
        request,
        "authentication/register.html",
        {"form": form_data, "registration_enabled": True},
    )


@login_required
def logout_page_view(request):
    if request.method == "POST":
        company_id = request.session.get("active_company_id")
        LoginActivity.objects.using("default").create(
            user=request.user,
            email_attempted=request.user.email,
            company_id=company_id,
            ip_address=get_client_ip(request),
            user_agent=(request.META.get("HTTP_USER_AGENT") or "")[:512],
            status=LoginActivity.Status.LOGOUT,
            reason="Web logout",
        )
        logout(request)
        messages.info(request, "You have been signed out.")
    return redirect("login")


@login_required
def switch_company_web_view(request):
    if request.method != "POST":
        return redirect("dashboard")
    target_id = request.POST.get("company_id")
    membership = (
        CompanyMembership.objects.using("default")
        .select_related("company")
        .filter(
            user=request.user,
            company_id=target_id,
            status=CompanyMembership.Status.ACTIVE,
            company__status=Company.Status.ACTIVE,
            company__is_active=True,
        )
        .first()
    )
    if membership is None:
        record_cross_tenant_block(request, request.user, str(target_id), None)
        return HttpResponseForbidden("Access denied: unverified company switch blocked.")

    request.session["active_company_id"] = str(membership.company.id)
    messages.success(request, f"Switched workspace to {membership.company.name}.")
    return redirect("dashboard")


@login_required
def company_dashboard_view(request):
    company = getattr(request, "tenant_company", None)
    if company is None:
        if request.user.is_superuser:
            return redirect("platform-dashboard")
        messages.warning(request, "No active company workspace selected.")
        return redirect("login")

    from apps.analytics.services import (
        get_inventory_analytics,
        get_purchase_analytics,
        get_sales_analytics,
    )
    from apps.inventory.models import Product, StockMovement
    from apps.inventory.services import get_inventory_valuation, get_low_stock_products
    from apps.warehouses.models import Warehouse

    employees = Employee.objects.select_related("role").all()
    roles = Role.objects.annotate(emp_count=Count("employees")).all()
    company_settings = CompanySettings.objects.first()
    audit_logs = TenantAuditLog.objects.all()[:10]
    valuation = get_inventory_valuation()
    low_stock_count = get_low_stock_products().count()
    recent_movements = StockMovement.objects.select_related("product", "warehouse").all()[:8]

    sales_analytics = get_sales_analytics()
    purchase_analytics = get_purchase_analytics()
    inv_analytics = get_inventory_analytics()

    # Build top 4 category/warehouse slices with percentage share for the donut chart
    mix_source = inv_analytics.get("by_category") or inv_analytics.get("by_warehouse") or []
    mix_title = "Inventory by Category" if inv_analytics.get("by_category") else "Inventory by Warehouse"
    mix_palette = ["#176d63", "#2aa39a", "#62c4bc", "#bcece8"]
    mix_total = sum(item["value"] for item in mix_source)
    mix_slices = []
    if mix_total > 0:
        top_items = mix_source[:3]
        remainder = sum(item["value"] for item in mix_source[3:])
        if remainder > 0:
            top_items.append({"label": "Others", "value": round(remainder, 2)})
        for idx, item in enumerate(top_items):
            pct = round((item["value"] / mix_total) * 100, 1)
            mix_slices.append(
                {
                    "label": item["label"],
                    "value": round(item["value"], 2),
                    "pct": pct,
                    "color": mix_palette[idx % len(mix_palette)],
                }
            )

    dashboard_charts = {
        "sales_series": sales_analytics.get("daily", []),
        "sales_monthly": sales_analytics.get("monthly", []),
        "mix_slices": mix_slices,
        "currency": company.currency,
    }

    context = {
        "active_nav": "dashboard",
        "company": company,
        "tenant_db_status": request.tenant_db.status if request.tenant_db else "unknown",
        "tenant_schema_version": request.tenant_db.schema_version if request.tenant_db else "",
        "employees": employees,
        "employee_count": employees.count(),
        "roles": roles,
        "role_count": roles.count(),
        "product_count": Product.objects.filter(is_active=True).count(),
        "warehouse_count": Warehouse.objects.filter(is_active=True).count(),
        "inventory_value": valuation["total_value"],
        "low_stock_count": low_stock_count,
        "total_sales_revenue": f"{sales_analytics['total_revenue']:,.2f}",
        "total_purchase_spend": f"{purchase_analytics['total_spend']:,.2f}",
        "sales_order_count": sales_analytics["order_count"],
        "purchase_order_count": purchase_analytics["order_count"],
        "revenue_growth_pct": sales_analytics["revenue_trend_growth_pct"],
        "mix_title": mix_title,
        "mix_slices": mix_slices,
        "dashboard_charts": dashboard_charts,
        "recent_movements": recent_movements,
        "company_settings": company_settings,
        "audit_logs": audit_logs,
    }
    return render(request, "erp/dashboard.html", context)


@login_required
def platform_dashboard_view(request):
    if not request.user.is_superuser:
        return HttpResponseForbidden("SaaS Super Admin access required.")

    from decimal import Decimal

    from apps.billing.models import PaymentRecord, Subscription, SubscriptionPlan
    from apps.platform.models import PlatformAnnouncement, SupportTicket

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "toggle_company":
            target = Company.objects.using("default").filter(id=request.POST.get("company_id")).first()
            if target:
                if target.status == Company.Status.ACTIVE:
                    target.status = Company.Status.SUSPENDED
                    target.is_active = False
                else:
                    target.status = Company.Status.ACTIVE
                    target.is_active = True
                target.save(using="default", update_fields=["status", "is_active", "updated_at"])
                messages.success(request, f"Updated {target.name} status to {target.status}.")
        elif action == "post_announcement":
            title = (request.POST.get("title") or "").strip()
            msg = (request.POST.get("message") or "").strip()
            if title and msg:
                PlatformAnnouncement.objects.using("default").create(
                    title=title,
                    message=msg,
                    severity=request.POST.get("severity") or "info",
                    created_by=request.user,
                )
                messages.success(request, "Platform announcement published.")
        return redirect("platform-dashboard")

    companies = (
        Company.objects.using("default")
        .select_related("tenant_database", "subscription", "subscription__plan")
        .annotate(member_count=Count("memberships"))
        .order_by("-created_at")
    )
    active_subs = (
        Subscription.objects.using("default")
        .select_related("plan")
        .filter(status=Subscription.Status.ACTIVE)
    )
    mrr = sum((s.mrr_contribution for s in active_subs), Decimal("0.00"))
    plans = SubscriptionPlan.objects.using("default").all()
    payments = PaymentRecord.objects.using("default").select_related("company", "plan")[:15]
    tickets = SupportTicket.objects.using("default").select_related("company", "submitted_by")[:15]
    announcements = PlatformAnnouncement.objects.using("default").all()[:10]
    audit_logs = PlatformAuditLog.objects.using("default").select_related("actor")[:20]

    context = {
        "companies": companies,
        "total_companies": companies.count(),
        "active_companies": companies.filter(status=Company.Status.ACTIVE).count(),
        "total_users": User.objects.using("default").count(),
        "mrr": mrr,
        "plans": plans,
        "payments": payments,
        "tickets": tickets,
        "announcements": announcements,
        "audit_logs": audit_logs,
    }
    return render(request, "platform/dashboard.html", context)
