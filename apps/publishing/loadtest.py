"""Publishing load test: how many posts per minute the dispatcher and the
publish task get through, and that each target is published exactly once
when several workers race.

Runs in one process: a fake adapter (sleeps like a platform API call) stands
in for the real ones, and a thread pool stands in for Celery workers, each
thread with its own database connection. It measures our code and the
database, not the platforms or the Celery broker.
"""
from __future__ import annotations

import queue
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from unittest import mock

from django.db import close_old_connections, connection, connections
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import Platform, SocialAccount
from apps.posts.models import Post, PostTarget
from apps.tenants.models import Tenant

from . import tasks
from .adapters.base import BaseAdapter, PublishResult


@dataclass
class Result:
    targets: int
    workers: int
    latency_ms: int
    seconds: float = 0.0
    published: int = 0
    failed: int = 0
    duplicates: int = 0
    queries_per_publish: float = 0.0
    dispatch_seconds: float = 0.0
    calls: Counter = field(default_factory=Counter)

    @property
    def per_minute(self) -> float:
        return round(self.published / self.seconds * 60, 1) if self.seconds else 0.0

    def summary(self) -> str:
        return (f"{self.targets} targets, {self.workers} workers, {self.latency_ms} ms per platform call: "
                f"{self.published} published, {self.failed} failed, {self.duplicates} published twice, "
                f"{self.seconds:.1f} s ({self.per_minute}/min), dispatch {self.dispatch_seconds:.2f} s, "
                f"{self.queries_per_publish:.1f} queries per publish")


def make_fake_adapter(latency_s: float, calls: Counter, lock: threading.Lock):
    class FakeAdapter(BaseAdapter):
        platform = "linkedin"
        supported_formats = {Post.Format.FEED}

        def validate(self, target):
            pass

        def publish(self, target) -> PublishResult:
            with lock:
                calls[target.id] += 1
            time.sleep(latency_s)
            return PublishResult(status="published", external_post_id=f"fake-{target.id}",
                                 external_url=f"https://example.invalid/{target.id}")
    return FakeAdapter


def seed(n: int, accounts: int = 10) -> Tenant:
    tenant = Tenant.objects.create(external_id=f"loadtest-{int(time.time() * 1000)}", name="Load test")
    accs = [SocialAccount.objects.create(tenant=tenant, platform=Platform.LINKEDIN, external_id=f"lt{i}",
                                         display_name=f"LT {i}", access_token="x") for i in range(accounts)]
    now = timezone.now()
    posts = Post.objects.bulk_create([Post(tenant=tenant, created_by="loadtest", caption=f"load {i}",
                                           scheduled_at=now) for i in range(n)])
    PostTarget.objects.bulk_create([PostTarget(post=p, account=accs[i % accounts], status="scheduled",
                                               publish_at=now) for i, p in enumerate(posts)])
    return tenant


def run(n: int = 500, workers: int = 8, latency_ms: int = 300, duplicate_deliveries: bool = True,
        keep: bool = False) -> Result:
    """duplicate_deliveries: hand every task to two workers, as a broker may
    redeliver after a crash; the claim step must stop the second one."""
    res = Result(targets=n, workers=workers, latency_ms=latency_ms)
    lock = threading.Lock()
    fake = make_fake_adapter(latency_ms / 1000, res.calls, lock)
    tenant = seed(n)
    q: queue.Queue[int] = queue.Queue()
    query_counts: list[int] = []

    def worker():
        close_old_connections()
        try:
            while True:
                tid = q.get()
                if tid < 0:
                    return
                with CaptureQueriesContext(connections["default"]) as ctx:
                    tasks.publish_target.run(tid)
                with lock:
                    query_counts.append(len(ctx.captured_queries))
        finally:
            connections.close_all()

    with mock.patch.dict("apps.publishing.adapters.REGISTRY", {Platform.LINKEDIN: fake}), \
         mock.patch.object(tasks.publish_target, "delay",
                           side_effect=lambda tid: [q.put(tid) for _ in range(2 if duplicate_deliveries else 1)]), \
         mock.patch.object(tasks, "_notify"):
        start = time.monotonic()
        with ThreadPoolExecutor(workers) as pool:
            futures = [pool.submit(worker) for _ in range(workers)]
            # the beat task runs every 30 s; here we call it until nothing is due
            d0 = time.monotonic()
            while tasks.dispatch_due_targets():
                pass
            res.dispatch_seconds = time.monotonic() - d0
            for _ in range(workers):
                q.put(-1)
            for f in futures:
                f.result()
        res.seconds = time.monotonic() - start

    statuses = Counter(PostTarget.objects.filter(post__tenant=tenant).values_list("status", flat=True))
    res.published = statuses.get("published", 0)
    res.failed = statuses.get("failed", 0)
    res.duplicates = sum(1 for c in res.calls.values() if c > 1)
    useful = [c for c in query_counts if c > 2]  # skip the "already claimed" no-ops
    res.queries_per_publish = sum(useful) / len(useful) if useful else 0.0
    if not keep:
        tenant.delete()
    connection.close()
    return res
