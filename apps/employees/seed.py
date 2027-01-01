"""Default permissions, roles, settings, and initial owner seeding for new tenants."""
from apps.tenants.context import tenant_atomic

from .models import CompanySettings, Employee, Permission, Role, TenantAuditLog

DEFAULT_PERMISSIONS = [
    # Employees & Access
    ("employees.view", "View employees", "employees"),
    ("employees.create", "Create / invite employees", "employees"),
    ("employees.update", "Update employees", "employees"),
    ("employees.deactivate", "Activate / deactivate employees", "employees"),
    ("roles.manage", "Create and edit roles & permissions", "employees"),
    ("settings.manage", "Update company profile and settings", "settings"),
    ("audit.view", "View tenant audit history", "settings"),
    # Inventory & Products (used by upcoming phases)
    ("products.view", "View products & categories", "inventory"),
    ("products.manage", "Create, edit, archive products", "inventory"),
    ("inventory.view", "View stock balances & ledger", "inventory"),
    ("inventory.adjust", "Perform stock adjustments & reconciliation", "inventory"),
    ("warehouses.view", "View warehouses", "warehouses"),
    ("warehouses.manage", "Manage warehouses & transfers", "warehouses"),
    # Purchases & Suppliers
    ("suppliers.manage", "Manage suppliers", "purchases"),
    ("purchases.view", "View purchase orders & receipts", "purchases"),
    ("purchases.create", "Create purchase orders", "purchases"),
    ("purchases.approve", "Approve / reject purchase orders", "purchases"),
    ("purchases.receive", "Record goods receipts", "purchases"),
    # Sales, Customers & Invoices
    ("customers.manage", "Manage customers", "sales"),
    ("sales.view", "View sales orders & shipments", "sales"),
    ("sales.create", "Create sales orders", "sales"),
    ("sales.approve", "Approve sales orders", "sales"),
    ("sales.dispatch", "Dispatch goods & manage returns", "sales"),
    ("invoices.manage", "Generate & manage invoices", "sales"),
    # Manufacturing
    ("manufacturing.view", "View BOMs & production orders", "manufacturing"),
    ("manufacturing.manage", "Manage BOMs & execute production", "manufacturing"),
    # Analytics & Reports
    ("analytics.view", "View business analytics dashboards", "analytics"),
    ("reports.export", "Export reports (PDF, Excel, CSV)", "reports"),
]

DEFAULT_ROLES = {
    "Company Owner": {
        "description": "Full unrestricted access to this company workspace.",
        "permissions": "__all__",
    },
    "Administrator": {
        "description": "Manages employees, roles, settings, and business operations.",
        "permissions": "__all__",
    },
    "Manager": {
        "description": "Cross-functional operational oversight and approvals.",
        "permissions": [
            "employees.view",
            "products.view",
            "inventory.view",
            "warehouses.view",
            "purchases.view",
            "purchases.approve",
            "sales.view",
            "sales.approve",
            "manufacturing.view",
            "analytics.view",
            "reports.export",
            "audit.view",
        ],
    },
    "Inventory Manager": {
        "description": "Manages products, warehouses, adjustments, and stock ledger.",
        "permissions": [
            "products.view",
            "products.manage",
            "inventory.view",
            "inventory.adjust",
            "warehouses.view",
            "warehouses.manage",
            "reports.export",
        ],
    },
    "Warehouse Staff": {
        "description": "Handles receiving, dispatch, and warehouse transfers.",
        "permissions": [
            "products.view",
            "inventory.view",
            "warehouses.view",
            "purchases.receive",
            "sales.dispatch",
        ],
    },
    "Purchase Manager": {
        "description": "Manages suppliers, purchase orders, and goods receipts.",
        "permissions": [
            "products.view",
            "inventory.view",
            "suppliers.manage",
            "purchases.view",
            "purchases.create",
            "purchases.approve",
            "purchases.receive",
            "reports.export",
        ],
    },
    "Sales Manager": {
        "description": "Manages customers, sales orders, shipments, and invoices.",
        "permissions": [
            "products.view",
            "inventory.view",
            "customers.manage",
            "sales.view",
            "sales.create",
            "sales.approve",
            "sales.dispatch",
            "invoices.manage",
            "analytics.view",
            "reports.export",
        ],
    },
    "Accountant": {
        "description": "Handles invoices, financial reports, and business analytics.",
        "permissions": [
            "products.view",
            "inventory.view",
            "purchases.view",
            "sales.view",
            "invoices.manage",
            "analytics.view",
            "reports.export",
            "audit.view",
        ],
    },
    "Production Manager": {
        "description": "Manages bills of materials and production orders.",
        "permissions": [
            "products.view",
            "inventory.view",
            "warehouses.view",
            "manufacturing.view",
            "manufacturing.manage",
            "reports.export",
        ],
    },
}


def seed_new_tenant(*, company, owner) -> Employee:
    """Seed a freshly provisioned tenant database (must run inside `tenant_context`)."""
    with tenant_atomic():
        perm_map = {}
        for codename, name, module in DEFAULT_PERMISSIONS:
            perm, _ = Permission.objects.get_or_create(
                codename=codename,
                defaults={"name": name, "module": module},
            )
            perm_map[codename] = perm

        all_perms = list(perm_map.values())
        role_map = {}
        for role_name, cfg in DEFAULT_ROLES.items():
            role, _ = Role.objects.get_or_create(
                name=role_name,
                defaults={
                    "description": cfg["description"],
                    "is_system": True,
                    "is_active": True,
                },
            )
            if cfg["permissions"] == "__all__":
                role.permissions.set(all_perms)
            else:
                role.permissions.set(
                    [perm_map[c] for c in cfg["permissions"] if c in perm_map]
                )
            role_map[role_name] = role

        if not CompanySettings.objects.exists():
            CompanySettings.objects.create(
                company_name=company.name,
                legal_name=company.legal_name or company.name,
                address=company.address,
                email=company.email,
                phone=company.phone,
                tax_registration=company.tax_id,
                currency=company.currency,
                timezone=company.timezone,
            )

        owner_employee, _ = Employee.objects.get_or_create(
            central_user_id=owner.id,
            defaults={
                "employee_code": "EMP-0001",
                "email": owner.email,
                "full_name": owner.full_name,
                "phone": owner.phone,
                "job_title": "Company Owner",
                "department": "Executive",
                "role": role_map["Company Owner"],
                "is_owner": True,
                "is_active": True,
            },
        )

        TenantAuditLog.objects.create(
            actor_user_id=owner.id,
            actor_email=owner.email,
            action="tenant.initialized",
            resource_type="CompanySettings",
            resource_id=str(owner_employee.id),
            metadata={
                "company_name": company.name,
                "tenant_code": company.tenant_code,
                "roles_created": len(role_map),
                "permissions_created": len(perm_map),
            },
        )
        return owner_employee
