from dataclasses import dataclass
from uuid import UUID

from django.contrib.auth.base_user import AbstractBaseUser
from django.core.exceptions import PermissionDenied
from core.paging import name_contains

from .models import Organization


@dataclass(frozen=True)
class Workspace:
    id: UUID
    name: str


def workspace(actor, org: UUID) -> Workspace:
    from core.permissions.policy import principal

    member = principal(actor, org)
    return Workspace(member.organization_id, member.organization.name)


def workspaces(actor: AbstractBaseUser, *, q="", window=None) -> tuple[Workspace, ...]:
    """Accept only a server-authenticated principal. Recheck status in SQL."""
    if not actor.is_authenticated or not actor.is_active:
        return ()
    rows = Organization.objects.filter(
        archived_at__isnull=True,
        membership__user_id=actor.pk,
        membership__user__is_active=True,
        membership__active=True,
    ).order_by("name", "id").values_list("id", "name")
    if q:
        rows = name_contains(rows, q)
    return tuple(Workspace(*row) for row in (window.select(rows) if window else rows))


@dataclass(frozen=True)
class MemberInfo:
    id: UUID
    email: str


def members(actor, org: UUID, *, team: UUID | None = None, q="", window=None) -> tuple[MemberInfo, ...]:
    from core.permissions.policy import require
    from .models import Membership

    if team is None:
        require(actor, org, "members.read", lock=False)
    else:
        require(actor, org, "teams.read", team, lock=False)
    rows = Membership.objects.filter(
        organization_id=org, active=True, user__is_active=True,
    )
    if team is not None:
        rows = rows.filter(teammember__team_id=team)
    if q:
        rows = rows.filter(user__email__icontains=q)
    rows = rows.order_by("id").values_list("id", "user__email")
    return tuple(MemberInfo(*row) for row in (window.select(rows) if window else rows))


@dataclass(frozen=True)
class RoleInfo:
    id: UUID
    name: str
    team: UUID | None
    system: bool
    rules: tuple[tuple[str, bool], ...]
    assigned_to: tuple[UUID, ...]


def roles(actor, org: UUID, *, q="", window=None) -> tuple[RoleInfo, ...]:
    from core.permissions.policy import require
    from .models import Role

    require(actor, org, "roles.manage", lock=False)
    rows = Role.objects.filter(organization_id=org).order_by("name").prefetch_related(
        "rule_set", "assignment_set",
    )
    if q:
        rows = name_contains(rows, q)
    if window:
        rows = window.select(rows)
    return tuple(RoleInfo(
        row.pk, row.name, row.team_id, row.system,
        tuple(sorted((rule.action, rule.allow) for rule in row.rule_set.all())),
        tuple(sorted(link.member_id for link in row.assignment_set.all())),
    ) for row in rows)


@dataclass(frozen=True)
class TeamInfo:
    id: UUID
    name: str


def team_info(actor, org: UUID, team: UUID) -> TeamInfo:
    from core.permissions.policy import readable_teams

    row = readable_teams(actor, org).filter(pk=team).first()
    if row is None:
        raise PermissionDenied
    return TeamInfo(*row)


def teams(actor, org: UUID, *, q="", window=None) -> tuple[TeamInfo, ...]:
    from core.permissions.policy import readable_teams

    rows = readable_teams(actor, org)
    if q:
        rows = name_contains(rows, q)
    return tuple(TeamInfo(*row) for row in (window.select(rows) if window else rows))
