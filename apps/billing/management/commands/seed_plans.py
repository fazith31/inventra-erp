from django.core.management.base import BaseCommand

from apps.billing.seed import seed_default_plans


class Command(BaseCommand):
    help = "Seed default SaaS subscription plans (Starter, Business, Enterprise)."

    def handle(self, *args, **options):
        plans = seed_default_plans()
        self.stdout.write(
            self.style.SUCCESS(f"Seeded {len(plans)} subscription plans cleanly.")
        )
