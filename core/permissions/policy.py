"""Authorization for trusted server principals. No ambient superuser bypass."""
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from core.identity.assurance import require_second_factor

from core.organizations.models import Membership, Organization, Rule, Team, TeamMember

TEAM_ACTIONS = frozenset({"teams.read", "teams.manage", "files.read", "files.upload"})
CUSTOM = TEAM_ACTIONS | {"teams.create", "members.read"}
ADMIN = CUSTOM | {"members.manage", "roles.manage", "modules.manage", "audit.read"}


def principal(actor, org: UUID, *, lock=False) -> Membership:
    if not actor.is_authenticated or not actor.is_active:
        raise PermissionDenied
    if lock:
        if not Organization.objects.select_for_update().filter(
            pk=org, archived_at=None
        ).exists():
            raise PermissionDenied
    member = Membership.objects.filter(
        organization_id=org, organization__archived_at=None,
        user_id=actor.pk, user__is_active=True, active=True,
    ).first()
    if member is None:
        raise PermissionDenied
    return member


def require(actor, org: UUID, action: str, team: UUID | None = None, *, lock=True):
    if action not in ADMIN or (team is not None) != (action in TEAM_ACTIONS):
        raise PermissionDenied
    member = principal(actor, org, lock=lock)
    scope = Q(role__team=None)
    if team is not None:
        if not Team.objects.filter(pk=team, organization_id=org).exists():
            raise PermissionDenied
        if TeamMember.objects.filter(team_id=team, member=member).exists():
            scope |= Q(role__team_id=team)
    decisions = set(Rule.objects.filter(
        scope, role__organization_id=org, role__assignment__member=member, action=action,
    ).values_list("allow", flat=True))
    if decisions != {True}:
        raise PermissionDenied
    if action not in {"teams.read", "members.read", "files.read", "files.upload"}:
        require_second_factor(actor)
    return member


def allowed(actor, org: UUID, action: str, team: UUID | None = None) -> bool:
    try:
        require(actor, org, action, team, lock=False)
    except PermissionDenied:
        return False
    return True


def readable_teams(actor, org: UUID):
    return _visible(actor, org, "teams.read")


def file_teams(actor, org: UUID):
    readable = readable_teams(actor, org).values("pk")
    return _visible(actor, org, "files.read").filter(pk__in=readable)


def _visible(actor, org, action):
    """Filter before returning names, including when a global grant has local exceptions."""
    from django.db.models import Exists, OuterRef

    member = principal(actor, org)
    scoped = TeamMember.objects.filter(member=member).values("team_id")
    rules = Rule.objects.filter(
        Q(role__team=None) | Q(role__team_id=OuterRef("pk"), role__team_id__in=scoped),
        role__organization_id=org, role__assignment__member=member, action=action,
    )
    return Team.objects.filter(
        Exists(rules.filter(allow=True)), ~Exists(rules.filter(allow=False)),
        organization_id=org,
    ).order_by("name", "id").values_list("id", "name")
