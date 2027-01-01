"""Comprehensive automated test suite verifying Phase 1 SaaS Multi-Tenant Isolation.

Verifies against REAL separate MySQL databases:
1. Company A & Company B register independently and receive distinct MySQL DBs.
2. Tenant DB passwords are encrypted at rest and never exposed via APIs.
3. Database router strictly segregates central vs. tenant tables and fails closed.
4. Both companies log in independently and receive tenant-scoped JWT tokens.
5. Employees, roles, and company settings created in A cannot be read by B (and vice versa).
6. Direct object-ID cross-tenant requests return 404/403 (never leak existence or data).
7. Spoofed `X-Company-ID` headers and `company_id` query parameters are blocked (403) and audited.
8. Unauthorized company switching is blocked (403).
9. Super Admin cannot access tenant business endpoints without explicit membership.
10. Suspending a company immediately revokes its API access.
"""
import MySQLdb
from django.conf import settings
from django.db import connections
from django.test import override_settings
from django.urls import reverse

from tests.base import LiveTenantTransactionTestCase
from rest_framework import status
from rest_framework.test import APIClient

from apps.accounts.models import LoginActivity, User
from apps.employees.models import CompanySettings, Employee, Role
from apps.platform.models import PlatformAuditLog
from apps.tenants.connections import close_tenant_connection
from apps.tenants.context import clear_current_tenant, tenant_context
from apps.tenants.crypto import decrypt_secret
from apps.tenants.exceptions import TenantContextMissingError
from apps.tenants.models import Company, TenantDatabase


@override_settings(TENANT_DB_PREFIX="erp_test_tenant_")
class MultiTenantIsolationTests(LiveTenantTransactionTestCase):
    """End-to-end isolation tests using real per-tenant MySQL databases."""

    def setUp(self):
        super().setUp()
        clear_current_tenant()
        self.created_tenant_dbs = []
        self.created_tenant_aliases = []
        self.client_a = APIClient()
        self.client_b = APIClient()
        self.anon_client = APIClient()

        # Register Company A
        self.reg_a_payload = {
            "full_name": "Alice Owner",
            "email": "alice@company-alpha.test",
            "phone": "+919999900001",
            "password": "StrongPassword!123",
            "password_confirm": "StrongPassword!123",
            "company_name": "Alpha Wholesale Pvt Ltd",
            "currency": "INR",
            "timezone": "Asia/Kolkata",
        }
        res_a = self.anon_client.post(
            reverse("accounts:register"), self.reg_a_payload, format="json"
        )
        self.assertEqual(res_a.status_code, status.HTTP_201_CREATED, res_a.data)
        self.data_a = res_a.data
        self.company_a = Company.objects.using("default").get(id=self.data_a["company"]["id"])
        self.tdb_a = self.company_a.tenant_database
        self.created_tenant_dbs.append(self.tdb_a.db_name)
        self.created_tenant_aliases.append(self.tdb_a.db_alias)

        # Register Company B
        self.reg_b_payload = {
            "full_name": "Bob Owner",
            "email": "bob@company-beta.test",
            "phone": "+919999900002",
            "password": "StrongPassword!456",
            "password_confirm": "StrongPassword!456",
            "company_name": "Beta Manufacturing Ltd",
            "currency": "USD",
            "timezone": "UTC",
        }
        res_b = self.anon_client.post(
            reverse("accounts:register"), self.reg_b_payload, format="json"
        )
        self.assertEqual(res_b.status_code, status.HTTP_201_CREATED, res_b.data)
        self.data_b = res_b.data
        self.company_b = Company.objects.using("default").get(id=self.data_b["company"]["id"])
        self.tdb_b = self.company_b.tenant_database
        self.created_tenant_dbs.append(self.tdb_b.db_name)
        self.created_tenant_aliases.append(self.tdb_b.db_alias)

        self.token_a = self.data_a["tokens"]["access"]
        self.token_b = self.data_b["tokens"]["access"]
        self.client_a.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token_a}")
        self.client_b.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token_b}")

    def tearDown(self):
        clear_current_tenant()
        # Clean up dynamically created tenant DBs & aliases after each test
        for alias in self.created_tenant_aliases:
            close_tenant_connection(alias)
            connections.databases.pop(alias, None)
            settings.DATABASES.pop(alias, None)

        # Clean up ONLY test-prefixed tenant DBs created by this test case
        if self.created_tenant_dbs:
            conn = MySQLdb.connect(
                host=settings.TENANT_PROVISION_DB_HOST,
                port=int(settings.TENANT_PROVISION_DB_PORT),
                user=settings.TENANT_PROVISION_DB_USER,
                passwd=settings.TENANT_PROVISION_DB_PASSWORD,
                autocommit=True,
            )
            try:
                with conn.cursor() as cursor:
                    for db_name in self.created_tenant_dbs:
                        if db_name.startswith("erp_test_tenant_"):
                            cursor.execute(f"DROP DATABASE IF EXISTS `{db_name}`")
            finally:
                conn.close()
        super().tearDown()

    def test_distinct_databases_and_encrypted_credentials(self):
        self.assertNotEqual(self.tdb_a.db_name, self.tdb_b.db_name)
        self.assertNotEqual(self.tdb_a.db_alias, self.tdb_b.db_alias)
        self.assertEqual(self.tdb_a.status, TenantDatabase.Status.ACTIVE)
        self.assertEqual(self.tdb_b.status, TenantDatabase.Status.ACTIVE)

        # Passwords are encrypted at rest and never exposed in API payloads
        if settings.TENANT_PROVISION_DB_PASSWORD:
            self.assertNotEqual(self.tdb_a.encrypted_password, settings.TENANT_PROVISION_DB_PASSWORD)
            self.assertEqual(
                decrypt_secret(self.tdb_a.encrypted_password),
                settings.TENANT_PROVISION_DB_PASSWORD,
            )
        self.assertNotIn("db_name", str(self.data_a))
        self.assertNotIn("encrypted_password", str(self.data_a))
        self.assertNotIn("db_password", str(self.data_a))

    def test_schema_segregation_between_central_and_tenant_dbs(self):
        with connections["default"].cursor() as cursor:
            cursor.execute("SHOW TABLES")
            central_tables = {row[0] for row in cursor.fetchall()}

        self.assertIn("accounts_user", central_tables)
        self.assertIn("tenants_company", central_tables)
        self.assertNotIn("employees_employee", central_tables)
        self.assertNotIn("employees_role", central_tables)

        with connections[self.tdb_a.db_alias].cursor() as cursor:
            cursor.execute("SHOW TABLES")
            tenant_tables = {row[0] for row in cursor.fetchall()}

        self.assertIn("employees_employee", tenant_tables)
        self.assertIn("employees_role", tenant_tables)
        self.assertIn("employees_company_settings", tenant_tables)
        self.assertNotIn("accounts_user", tenant_tables)
        self.assertNotIn("tenants_company", tenant_tables)

    def test_router_fails_closed_without_tenant_context(self):
        clear_current_tenant()
        with self.assertRaises(TenantContextMissingError):
            list(Employee.objects.all())

    def test_independent_login_and_tenant_data_isolation(self):
        # Independent login for A and B
        login_a = self.anon_client.post(
            reverse("accounts:login"),
            {"email": "alice@company-alpha.test", "password": "StrongPassword!123"},
            format="json",
        )
        login_b = self.anon_client.post(
            reverse("accounts:login"),
            {"email": "bob@company-beta.test", "password": "StrongPassword!456"},
            format="json",
        )
        self.assertEqual(login_a.status_code, status.HTTP_200_OK)
        self.assertEqual(login_b.status_code, status.HTTP_200_OK)
        self.assertNotEqual(
            login_a.data["active_company"]["id"],
            login_b.data["active_company"]["id"],
        )

        # Fetch a valid role ID from Company A
        roles_a = self.client_a.get(reverse("employees:roles-list"))
        self.assertEqual(roles_a.status_code, status.HTTP_200_OK)
        inv_role_a = next(
            r["id"] for r in roles_a.data["results"] if r["name"] == "Inventory Manager"
        )

        # Create a confidential employee inside Company A's database
        create_emp_a = self.client_a.post(
            reverse("employees:staff-list"),
            {
                "email": "secret.staff@company-alpha.test",
                "full_name": "Alpha Secret Staff",
                "role": inv_role_a,
                "password": "StaffPassword!123",
            },
            format="json",
        )
        self.assertEqual(create_emp_a.status_code, status.HTTP_201_CREATED, create_emp_a.data)
        alpha_emp_id = create_emp_a.data["id"]

        # Company A sees its own employee
        list_a = self.client_a.get(reverse("employees:staff-list"))
        emails_a = {e["email"] for e in list_a.data["results"]}
        self.assertIn("secret.staff@company-alpha.test", emails_a)
        self.assertNotIn("bob@company-beta.test", emails_a)

        # Company B sees ONLY its own employees and CANNOT fetch Alpha's employee by UUID
        list_b = self.client_b.get(reverse("employees:staff-list"))
        emails_b = {e["email"] for e in list_b.data["results"]}
        self.assertIn("bob@company-beta.test", emails_b)
        self.assertNotIn("alice@company-alpha.test", emails_b)
        self.assertNotIn("secret.staff@company-alpha.test", emails_b)

        cross_fetch = self.client_b.get(
            reverse("employees:staff-detail", kwargs={"pk": alpha_emp_id})
        )
        self.assertEqual(cross_fetch.status_code, status.HTTP_404_NOT_FOUND)

        # Verify Company Settings are also completely isolated
        self.client_a.patch(
            reverse("employees:settings"),
            {"invoice_prefix": "ALPHA-"},
            format="json",
        )
        settings_b = self.client_b.get(reverse("employees:settings"))
        self.assertEqual(settings_b.data["invoice_prefix"], "INV-")

    def test_spoofed_company_header_and_query_param_are_blocked(self):
        # Company A attempts to spoof Company B's ID via header
        res_hdr = self.client_a.get(
            reverse("employees:staff-list"),
            HTTP_X_COMPANY_ID=str(self.company_b.id),
        )
        self.assertEqual(res_hdr.status_code, status.HTTP_403_FORBIDDEN)

        # Company A attempts to spoof Company B's ID via query string
        res_qs = self.client_a.get(
            f"{reverse('employees:staff-list')}?company_id={self.company_b.id}"
        )
        self.assertEqual(res_qs.status_code, status.HTTP_403_FORBIDDEN)

        # Verify security audit logs recorded the blocked attempts
        self.assertTrue(
            LoginActivity.objects.using("default")
            .filter(status=LoginActivity.Status.BLOCKED)
            .exists()
        )
        self.assertTrue(
            PlatformAuditLog.objects.using("default")
            .filter(action="security.cross_tenant_blocked")
            .exists()
        )

    def test_unauthorized_company_switch_is_rejected(self):
        res = self.client_a.post(
            reverse("accounts:switch-company"),
            {"company_id": str(self.company_b.id)},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    def test_super_admin_cannot_read_tenant_business_data_directly(self):
        superadmin = User.objects.create_superuser(
            email="superadmin@inventorypro.test",
            password="SuperAdminPassword!99",
            full_name="Platform Super Admin",
        )
        login_res = self.anon_client.post(
            reverse("accounts:login"),
            {"email": "superadmin@inventorypro.test", "password": "SuperAdminPassword!99"},
            format="json",
        )
        self.assertEqual(login_res.status_code, status.HTTP_200_OK)
        admin_client = APIClient()
        admin_client.credentials(HTTP_AUTHORIZATION=f"Bearer {login_res.data['tokens']['access']}")

        # Allowed on platform registry endpoint
        companies_res = admin_client.get(reverse("saas_platform:companies"))
        self.assertEqual(companies_res.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(len(companies_res.data["results"]), 2)

        # Blocked from tenant business data endpoint
        tenant_res = admin_client.get(reverse("employees:staff-list"))
        self.assertEqual(tenant_res.status_code, status.HTTP_403_FORBIDDEN)

        # Blocked even when spoofing Company A's header
        spoof_res = admin_client.get(
            reverse("employees:staff-list"),
            HTTP_X_COMPANY_ID=str(self.company_a.id),
        )
        self.assertEqual(spoof_res.status_code, status.HTTP_403_FORBIDDEN)

    def test_suspended_company_loses_api_access(self):
        self.company_a.status = Company.Status.SUSPENDED
        self.company_a.is_active = False
        self.company_a.save(using="default", update_fields=["status", "is_active"])

        res = self.client_a.get(reverse("employees:staff-list"))
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_context_manager_guarantees_isolation_between_sequential_calls(self):
        with tenant_context(
            company_id=self.company_a.id,
            tenant_code=self.company_a.tenant_code,
            company_name=self.company_a.name,
            db_alias=self.tdb_a.db_alias,
        ):
            self.assertEqual(CompanySettings.objects.first().company_name, "Alpha Wholesale Pvt Ltd")
            self.assertEqual(Role.objects.count(), 9)

        with tenant_context(
            company_id=self.company_b.id,
            tenant_code=self.company_b.tenant_code,
            company_name=self.company_b.name,
            db_alias=self.tdb_b.db_alias,
        ):
            self.assertEqual(CompanySettings.objects.first().company_name, "Beta Manufacturing Ltd")
            self.assertEqual(Role.objects.count(), 9)

        with self.assertRaises(TenantContextMissingError):
            CompanySettings.objects.first()
