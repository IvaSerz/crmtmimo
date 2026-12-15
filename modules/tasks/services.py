"""Task permissions are narrower than team visibility. Never expose raw tasks."""
from dataclasses import dataclass
from datetime import datetime
import re
from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F, Q, Max

from core.activations import require_module
from core.events.services import record_change
from core.identity.assurance import require_second_factor
from core.objects.services import available_team_rows
from core.organizations.models import Rule, TeamMember
from core.permissions.policy import principal
from .manifest import TASKS
from .models import Assignee, Task


@dataclass(frozen=True)
class TaskInfo:
    id: UUID
    team: UUID
    team_name: str
    author: UUID
    title: str
    expected_result: str
    created_at: datetime
    assignees: tuple[UUID, ...]
    revision: int
    reviewer: UUID | None
    accepted: bool


def _scope(actor, org, *, lock=False):
    require_module(actor, org, TASKS.key, lock=lock)
    member = principal(actor, org)
    seats = TeamMember.objects.filter(member=member).values("team_id")
    teams = available_team_rows(actor, org, "core.team").filter(pk__in=seats)
    return member, teams


def _led(actor, member, teams):
    # A global administrator grant is not a team leadership appointment.
    try:
        require_second_factor(actor)
    except PermissionDenied:
        return teams.none()
    rules = Rule.objects.filter(role__organization_id=member.organization_id,
                                role__assignment__member=member, action="teams.manage")
    if rules.filter(allow=False, role__team=None).exists():
        return teams.none()
    grants = rules.filter(allow=True, role__team__isnull=False).values("role__team_id")
    denies = rules.filter(allow=False, role__team__isnull=False).values("role__team_id")
    return teams.filter(pk__in=grants).exclude(pk__in=denies)


def leadership(actor, org):
    member, teams = _scope(actor, org)
    return tuple(_led(actor, member, teams))


def _task_scope(actor, org, *, metrics=False):
    member, teams = _scope(actor, org)
    leaders = _led(actor, member, teams).values("pk")
    own = Assignee.objects.filter(member=member, seat__member=member,
                                  seat__team_id=F("task__team_id")).values("task_id")
    scope = Q(team_id__in=leaders) | Q(pk__in=own)
    if not metrics:
        scope |= Q(reviewer__seat__member=member, reviewer__seat__team_id=F("team_id"))
    rows = Task.objects.filter(scope, team__organization_id=org, team_id__in=teams.values("pk"))
    if metrics and not leaders.exists() and not rows.exists():
        raise PermissionDenied
    return rows


def _visible(actor, org):
    return _task_scope(actor, org).annotate(latest=Max("revisions__number", default=0)).select_related(
        "team", "reviewer__seat", "acceptance"
    ).prefetch_related("assignments").order_by("-created_at", "id")


def accessible(actor, org):
    return bool(leadership(actor, org)) or _visible(actor, org).exists()


def delegated_rows(actor, org, task_ids):
    """Intersect a bounded grant with live task permissions before projecting fields."""
    return tuple(
        {"id": pk, "title": title, "revision": number, "accepted": accepted is not None}
        for pk, title, number, accepted in _visible(actor, org).filter(pk__in=task_ids)
        .values_list("pk", "title", "latest", "acceptance__pk")
    )


def _info(task):
    seat = getattr(getattr(task, "reviewer", None), "seat", None)
    return TaskInfo(task.pk, task.team_id, task.team.name, task.author_id, task.title,
                    task.expected_result, task.created_at,
                    tuple(sorted(a.member_id for a in task.assignments.all() if a.seat_id)),
                    task.latest, seat.member_id if seat else None, hasattr(task, "acceptance"))


def listing(actor, org, *, q="", window=None):
    rows = _visible(actor, org)
    if q:
        rows = rows.filter(title__iregex=re.escape(q))
    return tuple(_info(row) for row in (window.select(rows) if window else rows))


def detail(actor, org, task):
    row = _visible(actor, org).filter(pk=task).first()
    if not row:
        raise PermissionDenied
    return _info(row)


def _candidates(member, team, action="teams.read"):
    # Only team participants with effective read access can receive a task.
    rules = Rule.objects.filter(Q(role__team=None) | Q(role__team_id=team),
                                role__organization_id=member.organization_id,
                                action=action, role__assignment__isnull=False)
    return TeamMember.objects.filter(
        team_id=team, member__organization_id=member.organization_id,
        member__active=True, member__user__is_active=True,
        member_id__in=rules.filter(allow=True).values("role__assignment__member_id"),
    ).exclude(member=member).exclude(
        member_id__in=rules.filter(allow=False).values("role__assignment__member_id"),
    )


def candidates(actor, org, team):
    member, teams = _scope(actor, org)
    if not _led(actor, member, teams).filter(pk=team).exists():
        raise PermissionDenied
    return tuple(_candidates(member, team).order_by("member__user__email").values_list(
        "member_id", "member__user__email"))


@transaction.atomic
def create(actor, org, *, team, title, expected_result, assignees):
    member, teams = _scope(actor, org, lock=True)
    if not _led(actor, member, teams).filter(pk=team).exists():
        raise PermissionDenied
    for value, maximum in ((title, 180), (expected_result, 4000)):
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum or "\0" in value:
            raise ValidationError("Проверьте название и ожидаемый результат.")
    if (not isinstance(assignees, (list, tuple)) or not assignees
            or not all(isinstance(pk, UUID) for pk in assignees)
            or len(set(assignees)) != len(assignees)):
        raise ValidationError("Выберите разных исполнителей.")
    seats = list(_candidates(member, team).filter(member_id__in=assignees))
    if len(seats) != len(assignees):
        raise PermissionDenied
    task = Task.objects.create(team_id=team, author=member, title=title.strip(),
                               expected_result=expected_result.strip())
    Assignee.objects.bulk_create([
        Assignee(task=task, seat=seat, member_id=seat.member_id) for seat in seats
    ])
    record_change(actor, org, "tasks.created", task.pk, team, module=TASKS.key)
    for seat in seats:
        record_change(actor, org, "tasks.assigned", task.pk, seat.member_id, module=TASKS.key)
    return task.pk
