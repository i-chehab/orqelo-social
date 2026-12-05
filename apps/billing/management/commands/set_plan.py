from django.core.management.base import BaseCommand, CommandError

from apps.billing.logic import set_plan
from apps.billing.models import Plan
from apps.tenants.models import Tenant


class Command(BaseCommand):
    help = "Activate or renew a workspace's plan after a manual payment."

    def add_arguments(self, parser):
        parser.add_argument("workspace", help='workspace id, e.g. "ws_1a2b..."')
        parser.add_argument("plan", help="plan code")
        parser.add_argument("--months", type=int, default=1)

    def handle(self, workspace, plan, months, **_):
        t = Tenant.objects.filter(external_id=workspace, source="studio").first()
        p = Plan.objects.filter(code=plan).first()
        if t is None or p is None:
            raise CommandError("Unknown workspace or plan.")
        set_plan(t, p, months=months)
        self.stdout.write(f"{t.name}: {p.name}, paid until {t.paid_until:%Y-%m-%d}")
