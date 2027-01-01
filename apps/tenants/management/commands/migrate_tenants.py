"""Run Django migrations across all active tenant databases (or a single tenant)."""
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.tenants.connections import register_tenant_connection
from apps.tenants.models import TenantDatabase


class Command(BaseCommand):
    help = "Run tenant-only database migrations across registered tenant databases."

    def add_arguments(self, parser):
        parser.add_argument(
            "--tenant",
            dest="tenant_code",
            help="Migrate only a specific tenant code (e.g. 0001).",
        )
        parser.add_argument(
            "--fake",
            action="store_true",
            help="Mark migrations as run without actually running SQL.",
        )

    def handle(self, *args, **options):
        qs = TenantDatabase.objects.using("default").select_related("company").filter(
            status__in=[
                TenantDatabase.Status.ACTIVE,
                TenantDatabase.Status.MIGRATING,
            ]
        )
        tenant_code = options.get("tenant_code")
        if tenant_code:
            qs = qs.filter(company__tenant_code=tenant_code)

        databases = list(qs)
        if not databases:
            self.stdout.write(self.style.WARNING("No matching tenant databases found."))
            return

        failures = 0
        for tenant_db in databases:
            self.stdout.write(f"Migrating {tenant_db.db_name} ({tenant_db.db_alias})...")
            try:
                alias = register_tenant_connection(tenant_db, force_refresh=True)
                call_command(
                    "migrate",
                    database=alias,
                    interactive=False,
                    fake=options.get("fake", False),
                    verbosity=1,
                )
                tenant_db.last_migrated_at = timezone.now()
                tenant_db.last_error = ""
                tenant_db.status = TenantDatabase.Status.ACTIVE
                tenant_db.save(
                    using="default",
                    update_fields=["last_migrated_at", "last_error", "status", "updated_at"],
                )
                self.stdout.write(self.style.SUCCESS(f"  OK: {tenant_db.db_name}"))
            except Exception as exc:
                failures += 1
                tenant_db.last_error = f"{type(exc).__name__}: migration failed"
                tenant_db.save(using="default", update_fields=["last_error", "updated_at"])
                self.stdout.write(
                    self.style.ERROR(f"  FAILED: {tenant_db.db_name} ({type(exc).__name__})")
                )

        if failures:
            self.stdout.write(self.style.ERROR(f"{failures} tenant migration(s) failed."))
        else:
            self.stdout.write(
                self.style.SUCCESS(f"Migrated {len(databases)} tenant database(s) cleanly.")
            )
