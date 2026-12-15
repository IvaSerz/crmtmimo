"""Public registry and graph services. Never expose an unfiltered queryset."""
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils.timezone import now

from core.activations import active_modules
from core.contracts import Reference
from core.events.services import record_change as _audit
from core.permissions.policy import readable_teams, require
from .models import Edge, Kind, Record


@dataclass(frozen=True)
class ObjectInfo:
    ref: Reference
    kind: str
    local_id: UUID
    team: UUID
    archived_at: datetime | None


@dataclass(frozen=True)
class Link:
    id: UUID
    source: UUID
    target: UUID
    kind: Kind


def _info(row):
    return ObjectInfo(Reference(row.pk, row.revision), row.kind, row.local_id,
                      row.team_id, row.archived_at)


def _link(row):
    return Link(row.pk, row.source_id, row.target_id, Kind(row.kind))


def _types(actor, org, lock=False):
    enabled = active_modules(actor, org, lock=lock)
    return {kind for module in settings.MODULE_CATALOG if module.key in enabled
            for kind in module.object_types if kind in settings.OBJECT_SOURCES}


def _visible(actor, org, *, lock=False, archived=False):
    kinds = _types(actor, org, lock)
    teams = readable_teams(actor, org).order_by().values("pk")
    return Record.objects.filter(organization_id=org, kind__in=kinds,
                                 team_id__in=teams, archived_at__isnull=not archived)


def _one(rows, pk):
    row = rows.filter(pk=pk).first()
    if not row:
        raise PermissionDenied
    return row


def _page(offset, limit):
    if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 100:
        raise ValidationError("Недопустимые параметры страницы")
    return slice(offset, offset + limit)


@transaction.atomic
def register(actor, org: UUID, kind: str, team: UUID, local_id: UUID) -> ObjectInfo:
    if kind not in _types(actor, org, lock=True):
        raise PermissionDenied
    require(actor, org, "teams.read", team, lock=False)
    require(actor, org, "teams.manage", team, lock=False)
    if not settings.OBJECT_SOURCES[kind](team, local_id):
        raise PermissionDenied
    row, created = Record.objects.get_or_create(
        organization_id=org, kind=kind, local_id=local_id, defaults={"team_id": team},
    )
    if row.team_id != team or row.archived_at is not None:
        raise PermissionDenied
    if created:
        _audit(actor, org, "object.registered", row.pk)
    return _info(row)


def get_object(actor, org: UUID, pk: UUID) -> ObjectInfo:
    return _info(_one(_visible(actor, org), pk))


def objects(actor, org: UUID, *, kind=None, team=None, offset=0, limit=50, window=None) -> tuple[ObjectInfo, ...]:
    rows = _visible(actor, org)
    if kind is not None:
        rows = rows.filter(kind=kind)
    if team is not None:
        rows = rows.filter(team_id=team)
    rows = rows.order_by("pk")
    return tuple(_info(row) for row in (window.select(rows) if window else rows[_page(offset, limit)]))


def archived(actor, org: UUID, team: UUID, *, offset=0, limit=50, window=None) -> tuple[ObjectInfo, ...]:
    require(actor, org, "teams.manage", team, lock=False)
    rows = _visible(actor, org, archived=True).filter(team_id=team).order_by("pk")
    return tuple(_info(row) for row in (window.select(rows) if window else rows[_page(offset, limit)]))


def available_ids(actor, org: UUID, kind: str, candidates: list[UUID]) -> set[UUID]:
    """Include unregistered rows for gradual adoption, restricted to readable teams.

    Used only by sources whose local primary key is the team UUID.
    """
    return set(available_team_rows(actor, org, kind).filter(pk__in=candidates).values_list("pk", flat=True))


def available_team_rows(actor, org: UUID, kind: str):
    """Authorized team-keyed sources, excluding archived records before pagination."""
    if kind not in _types(actor, org):
        raise PermissionDenied
    hidden = Record.objects.filter(
        organization_id=org, kind=kind, archived_at__isnull=False,
    ).values("local_id")
    return readable_teams(actor, org).exclude(pk__in=hidden)


@transaction.atomic
def _archive(actor, org, ref, archive):
    row = _one(_visible(actor, org, lock=True, archived=not archive), ref.object_id)
    require(actor, org, "teams.manage", row.team_id, lock=False)
    changed = Record.objects.filter(pk=row.pk, organization_id=org, revision=ref.revision).update(
        archived_at=now() if archive else None, revision=F("revision") + 1,
    )
    if not changed:
        raise ValidationError("Объект изменился", code="stale_revision")
    _audit(actor, org, "object.archived" if archive else "object.restored", row.pk)
    row.refresh_from_db()
    return _info(row)


def archive(actor, org: UUID, ref: Reference) -> ObjectInfo:
    return _archive(actor, org, ref, True)


def restore(actor, org: UUID, ref: Reference) -> ObjectInfo:
    return _archive(actor, org, ref, False)


def _pair(actor, org, source, target):
    rows = _visible(actor, org, lock=True).filter(pk__in=[source, target]).in_bulk()
    if source not in rows or target not in rows:
        raise PermissionDenied
    for team in {row.team_id for row in rows.values()}:
        require(actor, org, "teams.manage", team, lock=False)
    if source == target:
        raise ValidationError("Связь с самим собой запрещена")


@transaction.atomic
def connect(actor, org: UUID, source: UUID, target: UUID, kind: Kind) -> Link:
    _pair(actor, org, source, target)
    try:
        kind = Kind(kind)
    except ValueError:
        raise ValidationError("Неизвестный тип связи") from None
    if kind == Kind.RELATED and source > target:
        source, target = target, source
    try:
        edge, created = Edge.objects.get_or_create(
            organization_id=org, source_id=source, target_id=target, kind=kind,
        )
    except IntegrityError as exc:
        if "object cycle" not in str(exc):
            raise
        raise ValidationError("Связь нарушает ограничения графа", code="cycle") from None
    if created:
        _audit(actor, org, "edge.created", edge.pk)
    return _link(edge)


def links(actor, org: UUID, pk: UUID, *, kind=None, offset=0, limit=50, window=None) -> tuple[Link, ...]:
    visible = _visible(actor, org)
    _one(visible, pk)
    ids = visible.values("pk")
    rows = Edge.objects.filter(
        Q(source_id=pk) | Q(target_id=pk), organization_id=org,
        source_id__in=ids, target_id__in=ids,
    ).order_by("pk")
    if kind is not None:
        rows = rows.filter(kind=kind)
    return tuple(_link(row) for row in (window.select(rows) if window else rows[_page(offset, limit)]))


@transaction.atomic
def disconnect(actor, org: UUID, edge_id: UUID):
    visible = _visible(actor, org, lock=True).values("pk")
    row = _one(Edge.objects.filter(organization_id=org, source_id__in=visible,
                                   target_id__in=visible), edge_id)
    _pair(actor, org, row.source_id, row.target_id)
    row.delete()
    _audit(actor, org, "edge.removed", edge_id)
