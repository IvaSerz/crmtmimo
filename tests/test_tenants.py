from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.contrib.auth.models import AnonymousUser, Permission
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils.timezone import now

from core.identity.models import User
from core.organizations import commands as cmd
from core.organizations.models import (
    AccessChange, Assignment, Membership, Organization, Role, Team, TeamMember,
)
from core.organizations.services import members, roles, workspaces
from core.permissions.policy import allowed

pytestmark = pytest.mark.django_db


@pytest.fixture
def env(verified):
    op, a, b, user, peer = [
        User.objects.create_user(f"{name}@example.org")
        for name in ("operator", "adminA", "adminB", "shared", "peer")
    ]
    op.user_permissions.add(Permission.objects.get(
        content_type__app_label="organizations", codename="add_organization",
    ))
    verified(op, a, b, user)
    x = cmd.create_organization(op, "КАИРО", a.pk)
    y = cmd.create_organization(op, "ТИМиМО", b.pk)
    mx = cmd.add_member(a, x, user.pk)
    my = cmd.add_member(b, y, user.pk)
    tx = cmd.create_team(a, x, "Lab")
    ty = cmd.create_team(b, y, "Lab")
    return SimpleNamespace(op=op, a=a, b=b, user=user, peer=peer,
                           x=x, y=y, mx=mx, my=my, tx=tx, ty=ty)


def test_platform_permission_is_separate(env):
    e = env
    assert workspaces(e.op) == ()
    assert not allowed(e.op, e.x, "roles.manage")
    assert allowed(e.a, e.x, "members.manage")
    assert not allowed(e.a, e.y, "members.manage")
    assert not allowed(e.a, e.x, "unknown")
    assert AccessChange.objects.filter(actor=e.op, action="organization.created").count() == 2
    for actor in (e.a, AnonymousUser()):
        with pytest.raises(PermissionDenied):
            cmd.create_organization(actor, "Denied", e.a.pk)
    e.op.user_permissions.clear()
    with pytest.raises(PermissionDenied):
        cmd.create_organization(e.op, "Denied", e.a.pk)
    assert Organization.objects.count() == 2


def test_roles_and_revocation(env):
    e = env
    role = cmd.create_role(e.a, e.x, "Reader", {"members.read": True})
    cmd.set_role(e.a, e.x, role, e.mx, assigned=True)
    assert {m.email for m in members(e.user, e.x)} == {e.a.email, e.user.email}
    with pytest.raises(PermissionDenied):
        members(e.user, e.y)
    cmd.update_role(e.a, e.x, role, "Creator", {"teams.create": True})
    assert not allowed(e.user, e.x, "members.read")
    cmd.create_team(e.user, e.x, "Other")
    with pytest.raises(PermissionDenied):
        cmd.create_team(e.user, e.y, "Other")
    cmd.set_role(e.a, e.x, role, e.mx, assigned=False)
    assert not allowed(e.user, e.x, "teams.create")
    cmd.set_role(e.a, e.x, role, e.mx, assigned=True)
    cmd.delete_role(e.a, e.x, role)
    assert not allowed(e.user, e.x, "teams.create")


def test_team_scope_and_deny(env):
    e = env
    second = cmd.create_team(e.a, e.x, "Another")
    peer = cmd.add_member(e.a, e.x, e.peer.pk)
    lead = cmd.create_role(e.a, e.x, "Lead", {"teams.manage": True, "teams.read": True}, team=e.tx)
    with pytest.raises(PermissionDenied):
        cmd.set_role(e.a, e.x, lead, e.mx, assigned=True)
    cmd.set_team_member(e.a, e.x, e.tx, e.mx, present=True)
    cmd.set_role(e.a, e.x, lead, e.mx, assigned=True)
    cmd.set_team_member(e.user, e.x, e.tx, peer, present=True)
    assert {m.id for m in members(e.user, e.x, team=e.tx)} == {e.mx, peer}
    for team in (second, e.ty, uuid4()):
        with pytest.raises(PermissionDenied):
            members(e.user, e.x, team=team)
        with pytest.raises(PermissionDenied):
            cmd.set_team_member(e.user, e.x, team, peer, present=True)
    deny = cmd.create_role(e.a, e.x, "Blocked", {"teams.manage": False})
    cmd.set_role(e.a, e.x, deny, e.mx, assigned=True)
    with pytest.raises(PermissionDenied):
        cmd.set_team_member(e.user, e.x, e.tx, peer, present=False)
    cmd.set_role(e.a, e.x, deny, e.mx, assigned=False)
    cmd.set_team_member(e.user, e.x, e.tx, peer, present=False)
    cmd.set_team_member(e.a, e.x, e.tx, e.mx, present=False)
    cmd.set_team_member(e.a, e.x, e.tx, e.mx, present=True)
    assert not allowed(e.user, e.x, "teams.read", e.tx)


def test_foreign_references_and_escalation(env):
    e = env
    role = cmd.create_role(e.a, e.x, "Reader", {"teams.read": True})
    admin = next(r for r in roles(e.a, e.x) if r.system)
    count = AccessChange.objects.count()
    attempts = [
        lambda: cmd.set_team_member(e.a, e.x, e.tx, e.my, present=True),
        lambda: cmd.set_team_member(e.a, e.x, e.ty, e.mx, present=True),
        lambda: cmd.set_role(e.a, e.x, role, e.my, assigned=True),
        lambda: cmd.set_role(e.b, e.y, role, e.my, assigned=True),
        lambda: cmd.set_role(e.a, e.x, role, admin.assigned_to[0], assigned=True),
        lambda: cmd.set_role(e.a, e.x, admin.id, e.mx, assigned=True),
        lambda: cmd.delete_role(e.a, e.x, admin.id),
        lambda: cmd.create_role(e.a, e.x, "Foreign", {}, team=e.ty),
        lambda: cmd.remove_member(e.a, e.x, e.my),
        lambda: cmd.add_member(e.user, e.x, e.peer.pk),
        lambda: cmd.update_role(e.user, e.x, role, "Root", {}),
        lambda: roles(e.a, e.y),
    ]
    for attempt in attempts:
        with pytest.raises(PermissionDenied):
            attempt()
    assert AccessChange.objects.count() == count
    assert not TeamMember.objects.exists()


@pytest.mark.parametrize("rules", [
    {"roles.manage": True}, {"members.manage": True}, {"invalid": True}, {"teams.read": "false"},
])
def test_bad_rules_roll_back(env, rules):
    e = env
    with pytest.raises(ValidationError):
        cmd.create_role(e.a, e.x, "Bad", rules)
    assert not Role.objects.filter(name="Bad").exists()


def test_database_guards(env):
    e = env
    role = cmd.create_role(e.a, e.x, "Reader", {"teams.read": True})
    cmd.set_team_member(e.a, e.x, e.tx, e.mx, present=True)
    for operation in [
        lambda: TeamMember.objects.create(team_id=e.tx, member_id=e.my),
        lambda: TeamMember.objects.filter(team_id=e.tx).update(member_id=e.my),
        lambda: Assignment.objects.create(role_id=role, member_id=e.my),
        lambda: Role.objects.create(organization_id=e.x, team_id=e.ty, name="Wrong"),
        lambda: Team.objects.filter(pk=e.tx).update(organization_id=e.y, name="Moved"),
        lambda: Membership.objects.filter(pk=e.mx).update(organization_id=e.y, user=e.peer),
    ]:
        with pytest.raises(IntegrityError), transaction.atomic():
            operation()


def test_current_status_and_cleanup(env):
    e = env
    role = cmd.create_role(e.a, e.x, "Reader", {"teams.read": True})
    cmd.set_role(e.a, e.x, role, e.mx, assigned=True)
    cmd.set_team_member(e.a, e.x, e.tx, e.mx, present=True)
    cmd.remove_member(e.a, e.x, e.mx)
    assert not TeamMember.objects.filter(member_id=e.mx).exists()
    assert not Assignment.objects.filter(member_id=e.mx).exists()
    assert [w.id for w in workspaces(e.user)] == [e.y]
    User.objects.filter(pk=e.a.pk).update(is_active=False)
    Organization.objects.filter(pk=e.y).update(archived_at=now())
    for actor, org in ((e.a, e.x), (e.b, e.y)):
        with pytest.raises(PermissionDenied):
            cmd.create_team(actor, org, "Denied")


def test_team_listing_matches_policy(env, django_assert_num_queries):
    from core.organizations.services import teams

    e = env
    second = cmd.create_team(e.a, e.x, "Private")
    assert teams(e.user, e.x) == ()
    with pytest.raises(PermissionDenied):
        teams(e.a, e.y)
    cmd.set_team_member(e.a, e.x, second, e.mx, present=True)
    broad = cmd.create_role(e.a, e.x, "Reader", {"teams.read": True})
    narrow = cmd.create_role(e.a, e.x, "Exception", {"teams.read": False}, team=second)
    for role in (broad, narrow):
        cmd.set_role(e.a, e.x, role, e.mx, assigned=True)
    with django_assert_num_queries(2):
        assert [row.id for row in teams(e.user, e.x)] == [e.tx]
    assert not allowed(e.user, e.x, "teams.read", second)
    assert teams(e.user, e.y) == ()
