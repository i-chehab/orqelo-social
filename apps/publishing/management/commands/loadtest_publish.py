from django.core.management.base import BaseCommand

from apps.publishing import loadtest


class Command(BaseCommand):
    help = "Publishing throughput with a fake platform (see apps/publishing/loadtest.py). Uses the real database."

    def add_arguments(self, parser):
        parser.add_argument("--targets", type=int, default=500)
        parser.add_argument("--workers", type=int, default=8)
        parser.add_argument("--latency-ms", type=int, default=300, help="time a fake platform call takes")
        parser.add_argument("--no-duplicates", action="store_true", help="deliver each task once")
        parser.add_argument("--keep", action="store_true", help="keep the throwaway tenant and posts")

    def handle(self, *args, targets, workers, latency_ms, no_duplicates, keep, **opts):
        res = loadtest.run(targets, workers, latency_ms, duplicate_deliveries=not no_duplicates, keep=keep)
        self.stdout.write(res.summary())
        if res.duplicates or res.published != targets:
            raise SystemExit(1)
