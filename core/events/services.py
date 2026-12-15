"""Synchronous writes only. A worker dispatches committed envelopes."""
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.utils.timezone import is_aware

from core.contracts import Context, Event, Reference
from core.audit.services import append
from core.organizations.models import AccessChange
from .models import Outbox


def envelope(row: Outbox) -> Event:
    return Event(
        row.pk, Context(row.organization_id, row.actor_id, row.correlation),
        row.kind, row.version, Reference(row.subject_id, row.revision), row.occurred_at,
    )


def publish(event: Event, *, module="core", available_at=None) -> bool:
    """Trusted producer API. Reusing an ID with different content is an error."""
    if not connection.in_atomic_block:
        raise RuntimeError("Publish inside the domain transaction")
    due = available_at or event.occurred_at
    if (not is_aware(due) or not is_aware(event.occurred_at)
            or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", module)
            or module not in {item.key for item in settings.MODULE_CATALOG}
            or not re.fullmatch(r"[a-z][a-z0-9_.]{0,95}", event.kind)
            or event.version < 1 or event.subject.revision < 1):
        raise ValidationError("Invalid event")
    row, created = Outbox.objects.get_or_create(
        pk=event.id, defaults={
            "organization_id": event.context.organization, "actor_id": event.context.actor,
            "correlation": event.context.correlation, "module": module, "kind": event.kind,
            "version": event.version, "subject_id": event.subject.object_id,
            "revision": event.subject.revision, "occurred_at": event.occurred_at,
            "available_at": due,
        },
    )
    if not created and (envelope(row) != event or row.module != module or row.available_at != due):
        raise ValidationError("Event ID conflict")
    return created


@transaction.atomic
def record_change(actor, org, action, target, related=None, *, module="core", correlation=None):
    """v1 change events reference the immutable change identity, not mutable target data."""
    change = AccessChange.objects.create(
        actor_id=actor.pk, organization_id=org, action=action,
        target_id=target, related_id=related,
    )
    trace = append(change, correlation)
    publish(Event(
        change.pk, Context(org, actor.pk, trace), action, 1,
        Reference(change.pk, 1), change.created_at,
    ), module=module)
    return change
