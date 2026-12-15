from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID, uuid4

from django.core.exceptions import ValidationError
from django.db import transaction

from core.organizations.models import AccessChange, Organization
from core.permissions.policy import require
from .canonical_v1 import GENESIS, checksum
from .models import Seal


_context = ContextVar("audit_correlation", default=None)


@contextmanager
def correlation_scope(correlation=None):
    """Server-side scope for related commands, including nested calls."""
    value = correlation or _context.get() or uuid4()
    token = _context.set(value)
    try:
        yield value
    finally:
        _context.reset(token)


def append(change, correlation=None):
    org = change.organization_id
    Organization.objects.select_for_update().get(pk=org)
    tail = Seal.objects.filter(organization_id=org).order_by("-position").first()
    previous = tail.digest if tail else GENESIS
    position = tail.position + 1 if tail else 1
    trace = correlation or _context.get() or uuid4()
    Seal.objects.create(
        change=change, organization_id=org, position=position, correlation=trace,
        previous=previous, digest=checksum(change, position, previous, trace, False),
    )
    return trace


def history(actor, org: UUID, *, correlation=None, before=None, limit=50, action=None, window=None):
    require(actor, org, "audit.read", lock=False)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValidationError("Invalid page size")
    rows = Seal.objects.filter(organization_id=org, change__organization_id=org)
    if correlation is not None:
        rows = rows.filter(correlation=correlation)
    if action is not None:
        rows = rows.filter(change__action=action)
    if before is not None:
        if not 0 < before <= 2**63 - 1:
            raise ValidationError("Invalid cursor")
        rows = rows.filter(position__lt=before)
    rows = rows.select_related("change").order_by("-position")
    return tuple({
        "id": row.change_id, "position": row.position, "correlation": row.correlation,
        "actor": row.change.actor_id, "action": row.change.action, "at": row.change.created_at,
        "target": row.change.target_id, "related": row.change.related_id,
        "previous": row.previous, "digest": row.digest, "legacy": row.legacy,
    } for row in (window.select(rows) if window else rows[:limit]))


@transaction.atomic
def verify_chain(org: UUID, *, checkpoint=None):
    """Offline operator check. Returns a checkpoint for separate safekeeping."""
    from core.events.models import Outbox
    from django.db.models import OuterRef, Subquery

    if not Organization.objects.filter(pk=org).exists():
        raise ValidationError("Unknown organization")
    out = Outbox.objects.filter(pk=OuterRef("change_id"), organization_id=org,
                                actor_id=OuterRef("change__actor_id"), kind=OuterRef("change__action"),
                                subject_id=OuterRef("change_id"))
    rows = Seal.objects.filter(organization_id=org).select_related("change").annotate(
        event_correlation=Subquery(out.values("correlation")[:1]),
    ).order_by("position")
    head, count = GENESIS, 0
    anchored = checkpoint is None or checkpoint == (0, GENESIS)
    for row in rows.iterator():
        count += 1
        if (row.position != count or row.previous != head or row.change.organization_id != org
                or (not row.legacy and row.event_correlation != row.correlation)
                or row.digest != checksum(row.change, count, head, row.correlation, row.legacy)):
            raise ValidationError("Audit chain mismatch")
        head = row.digest
        if checkpoint == (count, head):
            anchored = True
    if count != AccessChange.objects.filter(organization_id=org).count():
        raise ValidationError("Unsealed audit entries")
    if not anchored:
        raise ValidationError("Audit checkpoint mismatch")
    return {"count": count, "head": head}
