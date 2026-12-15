"""Bounded DB worker. Handlers may perform local transactional writes only."""
from collections import Counter
from dataclasses import dataclass
from datetime import timedelta
from time import monotonic
from uuid import UUID, uuid4

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils.timezone import now

from core.events.models import Outbox
from core.events.services import envelope
from core.organizations.models import ModuleActivation
from core.permissions.policy import principal
from core.registry import activation_order
from .consumers import COUNTER, registry
from .models import Job, Receipt, State

MAX_ATTEMPTS = 5
LEASE = timedelta(seconds=60)


@dataclass(frozen=True)
class Lease:
    job_id: UUID
    token: UUID


class LostLease(Exception):
    pass


@transaction.atomic(durable=True)
def dispatch_one(org=None):
    """Fan out a single committed event. The marker and all jobs commit together."""
    stamp = now()
    rows = Outbox.objects.select_for_update().filter(
        dispatched_at=None, available_at__lte=stamp, organization__archived_at=None,
    )
    if org is not None:
        rows = rows.filter(organization_id=org)
    row = rows.order_by("available_at", "pk").first()
    if row is None:
        return False
    for consumer in registry().values():
        if "*" in consumer.kinds or row.kind in consumer.kinds:
            Job.objects.get_or_create(
                event=row, consumer=consumer.key,
                defaults={"module": consumer.module, "available_at": row.available_at},
            )
    row.dispatched_at = stamp
    row.save(update_fields=["dispatched_at"])
    return True


def _runnable(field):
    enabled = ModuleActivation.objects.filter(
        organization_id=OuterRef("event__organization_id"), key=OuterRef(field), enabled=True,
    )
    return Q(**{field: "core"}) | Exists(enabled)


def _release(job, state, code=""):
    job.state = state
    job.lease_token = job.lease_until = None
    job.error_code = code
    job.save(update_fields=["state", "attempts", "available_at", "error_code",
                            "lease_token", "lease_until", "requeues"])
    return state


@transaction.atomic(durable=True)
def claim(org=None) -> Lease | State | None:
    stamp = now()
    candidates = Job.objects.select_for_update().filter(
        Q(state=State.READY, available_at__lte=stamp)
        | Q(state=State.LEASED, lease_until__lte=stamp),
        _runnable("module"), _runnable("event__module"),
        event__organization__archived_at=None,
    )
    if org is not None:
        candidates = candidates.filter(event__organization_id=org)
    job = candidates.order_by("available_at", "pk").first()
    if job is None:
        return None
    if job.attempts >= MAX_ATTEMPTS:
        return _release(job, State.DEAD, "lease_exhausted")
    job.attempts += 1
    job.state = State.LEASED
    job.lease_until = stamp + LEASE
    job.lease_token = uuid4()
    job.save(update_fields=["state", "lease_until", "lease_token", "attempts"])
    return Lease(job.pk, job.lease_token)


def _owned(lease):
    job = Job.objects.select_for_update().select_related("event", "event__organization").filter(
        pk=lease.job_id, lease_token=lease.token, state=State.LEASED,
    ).first()
    if job is None or job.lease_until <= now():
        raise LostLease
    return job


@transaction.atomic(durable=True)
def _perform(lease):
    job = _owned(lease)
    if Receipt.objects.filter(job=job).exists():
        return _release(job, State.DONE)
    row = job.event
    handler = registry().get(job.consumer)
    if (handler is None or handler.module != job.module or
            ("*" not in handler.kinds and row.kind not in handler.kinds)):
        return _release(job, State.DEAD, "unknown_consumer")
    if row.version not in handler.versions:
        return _release(job, State.DEAD, "unsupported_version")
    enabled = set(ModuleActivation.objects.filter(
        organization_id=row.organization_id, enabled=True,
    ).values_list("key", flat=True))
    try:
        active = activation_order(settings.MODULE_CATALOG, enabled)
    except ValueError:
        return _release(job, State.DEAD, "invalid_configuration")
    if row.organization.archived_at or row.module not in active or job.module not in active:
        # A switch changed between the claim and execution. Do not spend a retry.
        job.attempts -= 1
        return _release(job, State.READY)
    event = envelope(row)
    if handler is not COUNTER:
        # Never reuse a browser session or assume the producer still has access.
        principal(row.actor, row.organization_id)
        if handler.authorize(row.actor, event) is not True:
            raise PermissionDenied
    handler.handle(event)
    Receipt.objects.create(job=job)
    if job.lease_until <= now():
        raise LostLease
    return _release(job, State.DONE)


@transaction.atomic(durable=True)
def _failure(lease, code, permanent=False):
    job = _owned(lease)
    if permanent or job.attempts >= MAX_ATTEMPTS:
        return _release(job, State.DEAD, code)
    job.available_at = now() + timedelta(seconds=15 * 2 ** (job.attempts - 1))
    return _release(job, State.READY, code)


def execute(lease: Lease):
    try:
        try:
            return _perform(lease)
        except LostLease:
            raise
        except PermissionDenied:
            return _failure(lease, "access_denied", permanent=True)
        except Exception:
            # Handler writes have rolled back. Never persist exception text or payloads.
            return _failure(lease, "handler_failed")
    except LostLease:
        return "stale"


@transaction.atomic(durable=True)
def requeue(org: UUID, job_id: UUID) -> bool:
    job = Job.objects.select_for_update(of=("self",)).filter(
        pk=job_id, event__organization_id=org, state=State.DEAD, receipt__isnull=True,
    ).first()
    if not job:
        return False
    job.requeues += 1
    job.attempts = 0
    job.available_at = now()
    _release(job, State.READY)
    return True


def run_batch(*, limit, seconds, org=None):
    if not 1 <= limit <= 1000 or not 1 <= seconds <= 300:
        raise ValueError("Invalid worker budget")
    deadline = monotonic() + seconds
    totals = Counter(dispatched=0, done=0, ready=0, dead=0, stale=0)
    for _ in range(limit):
        if monotonic() >= deadline:
            break
        dispatched = dispatch_one(org)
        totals["dispatched"] += int(dispatched)
        if monotonic() >= deadline:
            break
        lease = claim(org)
        if lease is None:
            if not dispatched:
                break
            continue
        result = execute(lease) if isinstance(lease, Lease) else lease
        totals[result] += 1
    return dict(totals)
