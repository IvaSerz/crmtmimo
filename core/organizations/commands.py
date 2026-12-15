"""Transactional commands. Tenant-local arguments are UUIDs, never ORM objects."""
from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from core.identity.models import User
from core.events.services import record_change as _record
from core.identity.assurance import require_second_factor
from core.permissions.policy import ADMIN, CUSTOM, TEAM_ACTIONS, require

from .models import (
    Assignment, Membership, Organization, Role, Rule, Team, TeamMember,
)


def _name(value, limit=120):
    if not isinstance(value, str) or not 0 < len(value.strip()) <= limit:
        raise ValidationError("Некорректное название")
    return value.strip()


def _get(model, **filters):
    row = model.objects.filter(**filters).first()
    if row is None:
        raise PermissionDenied
    return row


def _member(org, member_id):
    return _get(Membership, organization_id=org, pk=member_id, active=True, user__is_active=True)


@transaction.atomic
def create_organization(actor, name: str, administrator_id: UUID) -> UUID:
    if not actor.is_authenticated or not actor.is_active:
        raise PermissionDenied
    operator = _get(User, pk=actor.pk, is_active=True)
    if not operator.has_perm("organizations.add_organization"):
        raise PermissionDenied
    require_second_factor(actor)
    admin = _get(User, pk=administrator_id, is_active=True)
    org = Organization.objects.create(name=_name(name, 160))
    member = Membership.objects.create(organization=org, user=admin)
    role = Role.objects.create(organization=org, name="Администратор", system=True)
    Rule.objects.bulk_create([Rule(role=role, action=key, allow=True) for key in sorted(ADMIN)])
    Assignment.objects.create(member=member, role=role)
    _record(operator, org.pk, "organization.created", org.pk, member.pk)
    return org.pk


@transaction.atomic
def add_member(actor, org: UUID, user_id: UUID) -> UUID:
    require(actor, org, "members.manage")
    user = _get(User, pk=user_id, is_active=True)
    member, created = Membership.objects.get_or_create(organization_id=org, user=user)
    if not member.active:
        raise PermissionDenied
    if created:
        _record(actor, org, "member.added", member.pk)
    return member.pk


@transaction.atomic
def remove_member(actor, org: UUID, member_id: UUID):
    caller = require(actor, org, "members.manage")
    member = _member(org, member_id)
    if member == caller or Assignment.objects.filter(member=member, role__system=True).exists():
        raise PermissionDenied
    Assignment.objects.filter(member=member).delete()
    TeamMember.objects.filter(member=member).delete()
    member.active = False
    member.save(update_fields=["active"])
    _record(actor, org, "member.removed", member.pk)


@transaction.atomic
def create_team(actor, org: UUID, name: str) -> UUID:
    require(actor, org, "teams.create")
    team = Team.objects.create(organization_id=org, name=_name(name))
    _record(actor, org, "team.created", team.pk)
    return team.pk


@transaction.atomic
def set_team_member(actor, org: UUID, team: UUID, member_id: UUID, *, present: bool):
    caller = require(actor, org, "teams.manage", team)
    member = _member(org, member_id)
    if type(present) is not bool:
        raise PermissionDenied
    if member == caller or (not present and Assignment.objects.filter(
        member=member, role__team_id=team,
    ).exists()):
        # A team manager cannot erase a scoped deny by cycling membership.
        require(actor, org, "roles.manage")
    if present:
        _, changed = TeamMember.objects.get_or_create(team_id=team, member=member)
    else:
        Assignment.objects.filter(member=member, role__team_id=team).delete()
        changed, _ = TeamMember.objects.filter(team_id=team, member=member).delete()
    if changed:
        _record(actor, org, "team.joined" if present else "team.left", team, member.pk)


def _rules(role, rules):
    valid = TEAM_ACTIONS if role.team_id else CUSTOM
    if not isinstance(rules, dict) or any(
        key not in valid or type(value) is not bool for key, value in rules.items()
    ):
        raise ValidationError("Недопустимое правило")
    Rule.objects.filter(role=role).delete()
    Rule.objects.bulk_create([
        Rule(role=role, action=key, allow=value) for key, value in rules.items()
    ])


@transaction.atomic
def create_role(actor, org: UUID, name: str, rules: dict[str, bool], *, team: UUID | None = None) -> UUID:
    require(actor, org, "roles.manage")
    if team is not None:
        _get(Team, pk=team, organization_id=org)
    role = Role.objects.create(organization_id=org, team_id=team, name=_name(name))
    _rules(role, rules)
    _record(actor, org, "role.created", role.pk, team)
    return role.pk


@transaction.atomic
def update_role(actor, org: UUID, role_id: UUID, name: str, rules: dict[str, bool]):
    require(actor, org, "roles.manage")
    role = _get(Role, pk=role_id, organization_id=org, system=False)
    role.name = _name(name)
    role.save(update_fields=["name"])
    _rules(role, rules)
    _record(actor, org, "role.updated", role.pk)


@transaction.atomic
def delete_role(actor, org: UUID, role_id: UUID):
    require(actor, org, "roles.manage")
    role = _get(Role, pk=role_id, organization_id=org, system=False)
    role.delete()
    _record(actor, org, "role.deleted", role_id)


@transaction.atomic
def set_role(actor, org: UUID, role_id: UUID, member_id: UUID, *, assigned: bool):
    caller = require(actor, org, "roles.manage")
    role = _get(Role, pk=role_id, organization_id=org, system=False)
    member = _member(org, member_id)
    if caller == member or type(assigned) is not bool:
        raise PermissionDenied
    if assigned:
        if role.team_id:
            _get(TeamMember, team_id=role.team_id, member=member)
        _, changed = Assignment.objects.get_or_create(member=member, role=role)
    else:
        changed, _ = Assignment.objects.filter(member=member, role=role).delete()
    if changed:
        _record(actor, org, "role.granted" if assigned else "role.revoked", role_id, member_id)
