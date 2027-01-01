"""Run connectivity health checks against all registered tenant databases."""
from django.core.management.base import BaseCommand

from apps.tenants.connections import check_tenant_db_health
from apps.tenants.models import TenantDatabase


class Command(BaseCommand):
    help = "Verify connectivity to every registered tenant MySQL database."

    def handle(self, *args, **options):
        databases = list(TenantDatabase.objects.using("default").select_related("company"))
        if not databases:
            self.stdout.write(self.style.WARNING("No tenant databases registered yet."))
            return

        healthy_count = 0
        for tenant_db in databases:
            res = check_tenant_db_health(tenant_db, persist=True)
            if res["healthy"]:
                healthy_count += 1
                self.stdout.write(
                    self.style.SUCCESS(f"[OK]   {tenant_db.db_name} ({tenant_db.company.name})")
                )
            else:
                self.stdout.write(
                    self.style.ERROR(
                        f"[FAIL] {tenant_db.db_name} ({tenant_db.company.name}): {res['error']}"
                    )
                )

        self.stdout.write(f"Summary: {healthy_count}/{len(databases)} healthy.")
