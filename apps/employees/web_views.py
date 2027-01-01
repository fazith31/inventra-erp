"""Session-authenticated web UI for managing Employees, Custom Roles, Permissions & Invitations."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render

from apps.accounts.models import User
from apps.billing.enforcement import check_plan_quota
from apps.tenants.models import CompanyMembership

from .models import Employee, EmployeeInvitation, Permission, Role, TenantAuditLog


@login_required
def employees_page_view(request):
    company = getattr(request, "tenant_company", None)
    if company is None:
        return redirect("login")

    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "create_employee":
                allowed, limit = check_plan_quota(
                    company, "max_employees", Employee.objects.filter(is_active=True).count()
                )
                if not allowed:
                    messages.error(
                        request,
                        f"Employee limit reached ({limit}) for your current plan. Upgrade in Billing.",
                    )
                    return redirect("employees-page")

                email = (request.POST.get("email") or "").strip().lower()
                full_name = (request.POST.get("full_name") or "").strip()
                role = get_object_or_404(Role, id=request.POST.get("role"))
                password = request.POST.get("password") or ""
                if not email or not full_name:
                    messages.error(request, "Name and email are required.")
                elif Employee.objects.filter(email=email).exists():
                    messages.error(request, "An employee with this email already exists.")
                else:
                    with transaction.atomic(using="default"):
                        user = User.objects.using("default").filter(email=email).first()
                        if user is None:
                            user = User.objects.create_user(
                                email=email,
                                password=password or None,
                                full_name=full_name,
                            )
                        CompanyMembership.objects.using("default").update_or_create(
                            user=user,
                            company=company,
                            defaults={
                                "role_name": role.name,
                                "status": CompanyMembership.Status.ACTIVE,
                                "is_owner": False,
                            },
                        )
                    emp_code = f"EMP-{Employee.objects.count() + 1:04d}"
                    Employee.objects.create(
                        central_user_id=user.id,
                        employee_code=emp_code,
                        email=email,
                        full_name=full_name,
                        job_title=(request.POST.get("job_title") or "").strip(),
                        department=(request.POST.get("department") or "").strip(),
                        role=role,
                        is_owner=False,
                        is_active=True,
                    )
                    TenantAuditLog.objects.create(
                        actor_user_id=request.user.id,
                        actor_email=request.user.email,
                        action="employee.created",
                        resource_type="Employee",
                        metadata={"email": email, "role": role.name},
                    )
                    messages.success(request, f"Employee {full_name} added with role {role.name}.")

            elif action == "toggle_active":
                emp = get_object_or_404(Employee, id=request.POST.get("employee_id"))
                if emp.is_owner:
                    messages.error(request, "Company Owner cannot be deactivated.")
                else:
                    emp.is_active = not emp.is_active
                    emp.save(update_fields=["is_active", "updated_at"])
                    CompanyMembership.objects.using("default").filter(
                        user_id=emp.central_user_id, company=company
                    ).update(
                        status=CompanyMembership.Status.ACTIVE
                        if emp.is_active
                        else CompanyMembership.Status.SUSPENDED
                    )
                    messages.info(
                        request,
                        f"{emp.full_name} marked {'active' if emp.is_active else 'inactive'}.",
                    )

            elif action == "create_role":
                role_name = (request.POST.get("role_name") or "").strip()
                perm_ids = request.POST.getlist("permissions")
                if not role_name:
                    messages.error(request, "Role name is required.")
                else:
                    role, created = Role.objects.get_or_create(
                        name=role_name,
                        defaults={
                            "description": (request.POST.get("description") or "").strip(),
                            "is_system": False,
                            "is_active": True,
                        },
                    )
                    if created and perm_ids:
                        role.permissions.set(Permission.objects.filter(id__in=perm_ids))
                    messages.success(request, f"Role '{role.name}' saved.")

            elif action == "invite":
                email = (request.POST.get("email") or "").strip().lower()
                role = get_object_or_404(Role, id=request.POST.get("role"))
                EmployeeInvitation.issue(
                    email=email,
                    full_name=(request.POST.get("full_name") or "").strip(),
                    role=role,
                    invited_by_user_id=request.user.id,
                )
                messages.success(request, f"Invitation created for {email}.")
        except Exception as exc:
            messages.error(request, str(exc))
        return redirect("employees-page")

    return render(
        request,
        "erp/employees.html",
        {
            "active_nav": "employees",
            "employees": Employee.objects.select_related("role").all(),
            "roles": Role.objects.annotate(emp_count=Count("employees")).prefetch_related(
                "permissions"
            ),
            "permissions": Permission.objects.all(),
            "invitations": EmployeeInvitation.objects.select_related("role")[:20],
        },
    )
