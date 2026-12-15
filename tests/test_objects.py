from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError

from core.activations import set_enabled
from core.identity.models import User
from core.objects import services as graph
from core.objects.models import Record, Edge, Kind
from core.organizations import commands as cmd
from core.organizations.models import AccessChange, Membership
from modules.directory.models import TeamProfile
from modules.directory.services import describe, entries
from modules.directory_export.services import export_json


pytestmark = pytest.mark.django_db


@pytest.fixture
def env(verified):
    owner = User.objects.create_superuser("owner@example.org")
    reader = User.objects.create_user("reader@example.org")
    verified(owner)
    x, y = [cmd.create_organization(owner, name, owner.pk) for name in ("КАИРО", "ТИМиМО")]
    a, b, c = [cmd.create_team(owner, x, name) for name in "ABC"]
    other = cmd.create_team(owner, y, "A")

    def node(org, team):
        return graph.register(owner, org, "core.team", team, team).ref.object_id

    return SimpleNamespace(owner=owner, reader=reader, x=x, y=y, teams=(a, b, c),
                           a=node(x, a), b=node(x, b), c=node(x, c), d=node(y, other))


def test_identity_and_missing_sources(env):
    e = env
    team = e.teams[0]
    same = graph.register(e.owner, e.x, "core.team", team, team)
    assert same.ref.object_id == e.a
    assert AccessChange.objects.filter(action="object.registered", organization_id=e.x).count() == 3
    set_enabled(e.owner, e.x, "directory", True)
    for kind, pk in (("directory.profile", team), ("core.team", uuid4()), ("core.unknown", team)):
        with pytest.raises(PermissionDenied):
            graph.register(e.owner, e.x, kind, team, pk)
    assert len(graph.objects(e.owner, e.x)) == 3
    assert len(graph.objects(e.owner, e.y)) == 1


def test_cross_org_denied_even_for_dual_admin(env):
    e = env
    foreign = graph.get_object(e.owner, e.y, e.d)
    for pk in (e.d, uuid4()):
        with pytest.raises(PermissionDenied):
            graph.get_object(e.owner, e.x, pk)
        with pytest.raises(PermissionDenied):
            graph.links(e.owner, e.x, pk)
        with pytest.raises(PermissionDenied):
            graph.connect(e.owner, e.x, e.a, pk, Kind.USES)
    with pytest.raises(PermissionDenied):
        graph.archive(e.owner, e.x, foreign.ref)
    assert not Edge.objects.exists()


@pytest.mark.parametrize("kind", [Kind.DEPENDS_ON, Kind.PART_OF, Kind.VERSION_OF, Kind.BLOCKS])
def test_long_cycle_and_hidden_intermediate(env, kind):
    e = env
    graph.connect(e.owner, e.x, e.a, e.b, kind)
    graph.connect(e.owner, e.x, e.b, e.c, kind)
    graph.archive(e.owner, e.x, graph.get_object(e.owner, e.x, e.b).ref)
    with pytest.raises(ValidationError) as error:
        graph.connect(e.owner, e.x, e.c, e.a, kind)
    assert error.value.code == "cycle"
    assert Edge.objects.count() == 2
    assert graph.links(e.owner, e.x, e.a) == ()


def test_mixed_directions_and_unrestricted_links(env):
    e = env
    graph.connect(e.owner, e.x, e.a, e.b, Kind.DEPENDS_ON)
    graph.connect(e.owner, e.x, e.c, e.b, Kind.BLOCKS)
    with pytest.raises(ValidationError):
        graph.connect(e.owner, e.x, e.c, e.a, Kind.DEPENDS_ON)
    graph.connect(e.owner, e.x, e.c, e.a, Kind.CITES)
    graph.connect(e.owner, e.x, e.a, e.c, Kind.CITES)
    pair = graph.connect(e.owner, e.x, e.a, e.c, Kind.RELATED)
    assert graph.connect(e.owner, e.x, e.c, e.a, Kind.RELATED) == pair
    with pytest.raises(ValidationError):
        graph.connect(e.owner, e.x, e.a, e.a, Kind.USES)
    with pytest.raises(ValidationError):
        graph.connect(e.owner, e.x, e.a, e.c, "unsupported")
    graph.disconnect(e.owner, e.x, pair.id)
    assert pair not in graph.links(e.owner, e.x, e.c)


def test_database_constraints(env):
    e = env
    graph.connect(e.owner, e.x, e.a, e.b, Kind.PART_OF)
    with pytest.raises(ProtectedError):
        Record.objects.get(pk=e.a).delete()
    graph.archive(e.owner, e.x, graph.get_object(e.owner, e.x, e.c).ref)
    for a, b, kind in [
        (e.a, e.d, Kind.CITES), (uuid4(), e.a, Kind.USES), (e.a, e.c, Kind.CHECKS),
        (e.a, e.a, Kind.CITES), (e.a, e.b, "invalid"), (e.b, e.a, Kind.PART_OF),
        (e.a, e.b, Kind.PART_OF),
    ]:
        with pytest.raises(IntegrityError), transaction.atomic():
            Edge.objects.create(organization_id=e.x, source_id=a, target_id=b, kind=kind)
    for attempt in [
        lambda: Edge.objects.update(target_id=e.d),
        lambda: Record.objects.filter(pk=e.a).update(organization_id=e.y),
        lambda: Record.objects.create(organization_id=e.y, team_id=e.teams[0],
                                      kind="core.team", local_id=e.teams[0]),
        lambda: Record.objects.create(organization_id=e.x, team_id=e.teams[0],
                                      kind="directory.profile", local_id=e.teams[0]),
    ]:
        with pytest.raises(IntegrityError), transaction.atomic():
            attempt()


def test_visibility_filters_before_pagination_and_revocation(env):
    e = env
    member = cmd.add_member(e.owner, e.x, e.reader.pk)
    for team in e.teams[:2]:
        cmd.set_team_member(e.owner, e.x, team, member, present=True)
        role = cmd.create_role(e.owner, e.x, str(team), {"teams.read": True}, team=team)
        cmd.set_role(e.owner, e.x, role, member, assigned=True)
    visible = graph.connect(e.owner, e.x, e.a, e.b, Kind.USES)
    graph.connect(e.owner, e.x, e.a, e.c, Kind.USES)
    graph.connect(e.owner, e.x, e.c, e.b, Kind.USES)
    assert graph.links(e.reader, e.x, e.a, limit=1) == (visible,)
    assert graph.links(e.reader, e.x, e.b) == (visible,)
    assert {obj.ref.object_id for obj in graph.objects(e.reader, e.x)} == {e.a, e.b}
    with pytest.raises(PermissionDenied):
        graph.get_object(e.reader, e.x, e.c)
    with pytest.raises(PermissionDenied):
        graph.disconnect(e.reader, e.x, visible.id)
    with pytest.raises(PermissionDenied):
        graph.archive(e.reader, e.x, graph.get_object(e.reader, e.x, e.a).ref)
    Membership.objects.filter(pk=member).update(active=False)
    with pytest.raises(PermissionDenied):
        graph.links(e.reader, e.x, e.a)


def test_profile_lifecycle(env):
    e = env
    team = e.teams[0]
    set_enabled(e.owner, e.x, "directory", True)
    describe(e.owner, e.x, team, "Original")
    profile = graph.register(e.owner, e.x, "directory.profile", team, team)
    pk = profile.ref.object_id
    assert pk != e.a
    link = graph.connect(e.owner, e.x, pk, e.a, Kind.DOCUMENTS)
    describe(e.owner, e.x, team, "Updated")
    with pytest.raises(ValidationError):
        graph.archive(e.owner, e.x, profile.ref)
    current = graph.get_object(e.owner, e.x, pk)
    assert current.ref.revision == 2
    with pytest.raises(IntegrityError), transaction.atomic():
        TeamProfile.objects.filter(pk=team).delete()
    set_enabled(e.owner, e.x, "directory", False)
    assert graph.links(e.owner, e.x, e.a) == ()
    with pytest.raises(PermissionDenied):
        graph.get_object(e.owner, e.x, pk)
    set_enabled(e.owner, e.x, "directory", True)
    set_enabled(e.owner, e.x, "directory_export", True)
    hidden = graph.archive(e.owner, e.x, current.ref)
    assert graph.archived(e.owner, e.x, team) == (hidden,)
    assert graph.links(e.owner, e.x, e.a) == ()
    assert "Updated" not in export_json(e.owner, e.x)
    with pytest.raises(PermissionDenied):
        describe(e.owner, e.x, team, "Tampered")
    with pytest.raises(PermissionDenied):
        graph.links(e.owner, e.x, pk)
    with pytest.raises(PermissionDenied):
        graph.register(e.owner, e.x, "directory.profile", team, team)
    restored = graph.restore(e.owner, e.x, hidden.ref)
    assert restored.ref.revision == 4 and restored.ref.object_id == pk
    assert entries(e.owner, e.x)[0].description == "Updated"
    assert graph.links(e.owner, e.x, pk) == graph.links(e.owner, e.x, e.a) == (link,)
