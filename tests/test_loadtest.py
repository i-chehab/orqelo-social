"""Small run of the publishing load test: every target published exactly
once even when each task is delivered twice, and the dispatcher empties a
backlog bigger than one batch in a single run."""
from unittest import mock

import pytest
from django.utils import timezone

from apps.posts.models import PostTarget
from apps.publishing import loadtest, tasks


@pytest.mark.django_db(transaction=True)
def test_each_target_once_under_double_delivery():
    res = loadtest.run(n=60, workers=6, latency_ms=5, duplicate_deliveries=True)
    assert res.published == 60 and res.failed == 0 and res.duplicates == 0
    assert all(c == 1 for c in res.calls.values()) and len(res.calls) == 60
    assert res.queries_per_publish <= 10, res.summary()


@pytest.mark.django_db
def test_dispatch_empties_several_batches(settings):
    tenant = loadtest.seed(450, accounts=3)
    with mock.patch.object(tasks.publish_target, "delay"), mock.patch.object(tasks, "DISPATCH_BATCH", 200):
        assert tasks.dispatch_due_targets() == 450
    assert PostTarget.objects.filter(post__tenant=tenant, status="queued").count() == 450
    assert PostTarget.objects.filter(post__tenant=tenant, status="scheduled", publish_at__lte=timezone.now()).count() == 0
