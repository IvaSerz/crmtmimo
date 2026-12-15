from dataclasses import dataclass
from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError
from django.db import transaction

from core.activations import require_module
from core.events.services import record_change
from core.objects.services import available_team_rows
from core.permissions.policy import require
from core.paging import name_contains

from .manifest import DIRECTORY
from .models import TeamProfile


@dataclass(frozen=True)
class Entry:
    id: UUID
    name: str
    description: str


@transaction.atomic
def describe(actor, org: UUID, team: UUID, description: str) -> None:
    require_module(actor, org, DIRECTORY.key, lock=True)
    require(actor, org, "teams.manage", team)
    if not isinstance(description, str) or len(description) > 500:
        raise ValidationError("Описание команды должно содержать до 500 символов")
    try:
        TeamProfile.objects.update_or_create(
            team_id=team, defaults={"description": description.strip()},
        )
    except IntegrityError as exc:
        if "invalid profile update" not in str(exc):
            raise
        raise PermissionDenied from None
    record_change(actor, org, "directory.profile_changed", team, module=DIRECTORY.key)


def entries(actor, org: UUID, *, q="", window=None) -> tuple[Entry, ...]:
    require_module(actor, org, DIRECTORY.key)
    rows = available_team_rows(actor, org, "directory.profile")
    if q:
        rows = name_contains(rows, q)
    visible = tuple(window.select(rows) if window else rows)
    descriptions = dict(TeamProfile.objects.filter(
        team__organization_id=org, team_id__in=[pk for pk, _ in visible],
    ).values_list("team_id", "description"))
    return tuple(Entry(pk, name, descriptions.get(pk, "")) for pk, name in visible)
