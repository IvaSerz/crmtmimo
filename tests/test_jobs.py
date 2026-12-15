import json
from dataclasses import replace
from datetime import timedelta
from io import StringIO
from uuid import uuid4

import pytest
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.utils.timezone import now

from core.activations import set_enabled
from core.contracts import Event, Context, Reference
from core.events.models import Outbox
from core.events.services import publish
from core.identity.models import User
from core.jobs import worker
from core.jobs.consumers import Consumer
from core.jobs.models import EventCount, Job, Receipt, State
from core.organizations.commands import create_team
from core.organizations.models import AccessChange, Assignment, Membership, Organization, Rule, Role, Team

pytestmark = pytest.mark.django_db


@pytest.fixture
def event(verified):
    actor = User.objects.create_user("worker@example.org")
    verified(actor)
    org = Organization.objects.create(name="Lab")
    membership = Membership.objects.create(user=actor, organization=org)
    role = Role.objects.create(organization=org, name="Admin", system=True)
    for action in ("teams.create", "modules.manage"):
        Rule.objects.create(role=role, action=action, allow=True)
    Assignment.objects.create(member=membership, role=role)
    item = Event(uuid4(), Context(org.pk, actor.pk, uuid4()), "sample.changed", 1,
                 Reference(uuid4(), 1), now())
    return item, actor


def queue(item, **kwargs):
    with transaction.atomic():
        assert publish(item, **kwargs)
    assert worker.dispatch_one(item.context.organization)


def run(**kwargs):
    return worker.run_batch(limit=20, seconds=5, **kwargs)


def test_atomic_rollback_and_success(event, monkeypatch):
    item, actor = event
    org = item.context.organization
    with pytest.raises(RuntimeError), transaction.atomic():
        create_team(actor, org, "Rollback")
        assert Outbox.objects.count() == 1
        raise RuntimeError("abort")
    assert not Team.objects.exists() and not AccessChange.objects.exists()
    assert not Outbox.objects.exists()
    with monkeypatch.context() as patch:
        def broken(*args, **kwargs):
            raise IntegrityError("outbox unavailable")
        patch.setattr("core.events.services.publish", broken)
        with pytest.raises(IntegrityError):
            create_team(actor, org, "Broken")
    assert not Team.objects.exists() and not AccessChange.objects.exists()
    team = create_team(actor, org, "OK")
    audit = AccessChange.objects.get(target_id=team)
    out = Outbox.objects.get()
    assert out.subject_id == out.pk == audit.pk
    assert out.kind == "team.created" and out.actor_id == actor.pk
    assert run()["done"] == 1
    assert EventCount.objects.get().count == 1


def test_replay_and_immutable_ids(event):
    item, _ = event
    queue(item)
    with transaction.atomic():
        assert not publish(item)
        with pytest.raises(ValidationError):
            publish(replace(item, subject=Reference(uuid4(), 1)))
    with pytest.raises(IntegrityError), transaction.atomic():
        Outbox.objects.update(organization_id=uuid4())
    with pytest.raises(IntegrityError), transaction.atomic():
        Job.objects.update(consumer="wrong")
    assert run()["done"] == 1
    # Redelivery after a lost dispatch marker and inconsistent ready status.
    Outbox.objects.update(dispatched_at=None)
    Job.objects.update(state=State.READY)
    assert run()["dispatched"] == 1
    assert Job.objects.count() == Receipt.objects.count() == 1
    assert EventCount.objects.get().count == 1
    assert run()["done"] == 0


def test_failure_between_effect_and_receipt(event, monkeypatch):
    item, _ = event
    queue(item)
    lease = worker.claim()
    def fail(**kwargs):
        raise RuntimeError("sensitive exception text")
    with monkeypatch.context() as patch:
        patch.setattr(Receipt.objects, "create", fail)
        assert worker.execute(lease) == State.READY
    assert not EventCount.objects.exists() and not Receipt.objects.exists()
    job = Job.objects.get()
    assert job.error_code == "handler_failed" and job.attempts == 1
    assert worker.claim() is None
    Job.objects.update(available_at=now())
    assert run()["done"] == 1
    assert EventCount.objects.get().count == 1 and Receipt.objects.count() == 1


def test_interrupted_worker_and_fencing(event):
    item, _ = event
    queue(item)
    old = worker.claim()
    assert worker.claim() is None
    Job.objects.update(lease_until=now() - timedelta(seconds=1))
    new = worker.claim()
    assert new.job_id == old.job_id and new.token != old.token
    assert worker.execute(old) == "stale"
    assert not Receipt.objects.exists()
    assert worker.execute(new) == State.DONE
    assert worker.execute(new) == "stale"
    assert Job.objects.get().attempts == 2 and EventCount.objects.get().count == 1


def test_backoff_quarantine_and_manual_requeue(event, settings, monkeypatch):
    item, _ = event
    def fail(event):
        raise ValueError("private details")
    sub = Consumer("core.broken", "core", (item.kind,), fail, lambda actor, event: True)
    settings.JOB_CONSUMERS = (sub,)
    queue(item)
    clock = now()
    monkeypatch.setattr(worker, "now", lambda: clock)
    for delay in (15, 30, 60, 120):
        run()
        job = Job.objects.get(consumer=sub.key)
        assert job.available_at == clock + timedelta(seconds=delay)
        assert job.state == State.READY
        assert worker.claim() is None
        clock = job.available_at
    assert run()["dead"] == 1
    job.refresh_from_db()
    assert job.state == State.DEAD and job.attempts == 5
    status = StringIO()
    call_command("job_status", "--organization", str(item.context.organization), stdout=status)
    assert json.loads(status.getvalue())["quarantine"][0]["id"] == str(job.pk)
    assert "private details" not in status.getvalue()
    assert worker.claim() is None
    assert not worker.requeue(uuid4(), job.pk)
    settings.JOB_CONSUMERS = (replace(sub, handle=lambda e: None),)
    call_command("retry_job", str(job.pk), "--organization", str(item.context.organization),
                 stdout=StringIO())
    assert run()["done"] == 1
    job.refresh_from_db()
    assert job.requeues == 1 and job.attempts == 1 and job.state == State.DONE
    assert not worker.requeue(item.context.organization, job.pk)
    assert Receipt.objects.count() == 2


def test_crash_budget_and_unsupported_version(event):
    item, _ = event
    queue(item)
    for _ in range(worker.MAX_ATTEMPTS):
        assert isinstance(worker.claim(), worker.Lease)
        Job.objects.update(lease_until=now() - timedelta(seconds=1))
    assert worker.claim() == State.DEAD
    assert Job.objects.get().error_code == "lease_exhausted"
    queue(replace(item, id=uuid4(), version=2))
    assert run()["dead"] == 1
    assert Job.objects.filter(error_code="unsupported_version").count() == 1
    assert not Receipt.objects.exists()


def test_pause_between_claim_and_execution(event):
    item, actor = event
    org = item.context.organization
    set_enabled(actor, org, "directory", True)
    run()
    queue(item, module="directory")
    lease = worker.claim()
    set_enabled(actor, org, "directory", False)
    assert worker.execute(lease) == State.READY
    run()
    waiting = Job.objects.get(event_id=item.id)
    assert waiting.attempts == 0 and waiting.state == State.READY
    assert worker.claim() is None
    set_enabled(actor, org, "directory", True)
    run()
    assert Receipt.objects.filter(job=waiting).exists()


def test_subscriber_activation_and_revocation(event, settings):
    item, actor = event
    org = item.context.organization
    effects = []
    sub = Consumer("directory.consume", "directory", (item.kind,), effects.append,
                   lambda actor, event: True)
    settings.JOB_CONSUMERS = (sub,)
    queue(item)
    assert run()["done"] == 1 and effects == []
    set_enabled(actor, org, "directory", True)
    Membership.objects.filter(user=actor).update(active=False)
    assert run()["dead"] == 1
    assert effects == []
    assert Job.objects.get(consumer=sub.key).error_code == "access_denied"


def test_cron_isolation_scheduling_and_limits(event):
    item, _ = event
    other = Organization.objects.create(name="Other")
    second = replace(item, id=uuid4(), context=replace(item.context, organization=other.pk))
    with transaction.atomic():
        publish(item)
        publish(second)
        publish(replace(item, id=uuid4()), available_at=now() + timedelta(days=1))
    output = StringIO()
    call_command("run_jobs", "--organization", str(other.pk), "--limit", "1", stdout=output)
    assert json.loads(output.getvalue())["done"] == 1
    assert EventCount.objects.get().organization_id == other.pk
    assert not Job.objects.filter(event__organization_id=item.context.organization).exists()
    assert run(org=item.context.organization)["done"] == 1
    assert Outbox.objects.filter(dispatched_at=None).count() == 1
    with pytest.raises(CommandError):
        call_command("run_jobs", "--limit", "0")


def test_dispatch_rolls_back_whole_batch(event, settings, monkeypatch):
    item, _ = event
    settings.JOB_CONSUMERS = (
        Consumer("core.another", "core", (item.kind,), lambda e: None, lambda a, e: True),
    )
    with transaction.atomic():
        publish(item)
    original = Job.objects.get_or_create
    def fail_second(**kwargs):
        if kwargs["consumer"] == "core.another":
            raise RuntimeError
        return original(**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(Job.objects, "get_or_create", fail_second)
        with pytest.raises(RuntimeError):
            worker.dispatch_one()
    assert not Job.objects.exists() and Outbox.objects.get().dispatched_at is None
    assert run()["done"] == 2


def test_handler_expiration_rolls_back_effect(event, settings, monkeypatch):
    item, _ = event
    clock = now()
    monkeypatch.setattr(worker, "now", lambda: clock)

    def too_slow(e):
        nonlocal clock
        EventCount.objects.create(organization_id=e.context.organization, kind="temporary")
        clock += worker.LEASE

    settings.JOB_CONSUMERS = (
        Consumer("core.slow", "core", (item.kind,), too_slow, lambda actor, e: True),
    )
    queue(item)
    # Keep the system projection out of this isolated lease test.
    Job.objects.filter(consumer="core.event_count").update(available_at=clock + timedelta(days=1))
    assert worker.execute(worker.claim()) == "stale"
    assert not EventCount.objects.exists() and not Receipt.objects.exists()
    assert isinstance(worker.claim(), worker.Lease)


def test_archived_organization_and_time_budget(event, monkeypatch):
    item, _ = event
    queue(item)
    readings = iter([0, 10])
    monkeypatch.setattr(worker, "monotonic", lambda: next(readings))
    assert worker.run_batch(limit=50, seconds=1)["done"] == 0
    Organization.objects.filter(pk=item.context.organization).update(archived_at=now())
    assert worker.claim() is None
    assert Job.objects.get().attempts == 0


def test_unauthorized_subscriber_and_private_status(event, settings):
    item, _ = event
    settings.JOB_CONSUMERS = (
        Consumer("core.private", "core", (item.kind,), lambda e: pytest.fail("not allowed"),
                 lambda actor, e: False),
    )
    queue(item)
    assert run()["dead"] == 1
    assert Job.objects.get(consumer="core.private").error_code == "access_denied"
    status = StringIO()
    call_command("job_status", "--organization", str(uuid4()), stdout=status)
    assert json.loads(status.getvalue())["quarantine"] == []
