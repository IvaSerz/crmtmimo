import json
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError
from django.utils.timezone import now

from core.activations import configuration, history, require_module, set_enabled
from core.contracts import Manifest
from core.identity.models import User
from core.organizations import commands as cmd
from core.organizations.models import (
    AccessChange, Membership, ModuleActivation, ModuleTransition, Organization,
)
from modules.directory.models import TeamProfile
from modules.directory.services import describe, entries
from modules.directory_export.services import export_json

pytestmark = pytest.mark.django_db
BASE = "directory"
EXPORT = "directory_export"


@pytest.fixture
def env(verified):
    op = User.objects.create_superuser("operator@example.org")
    a, b = [User.objects.create_user(f"{key}@example.org") for key in ("alice", "bob")]
    verified(op, a, b)
    x = cmd.create_organization(op, "КАИРО", a.pk)
    y = cmd.create_organization(op, "ТИМиМО", b.pk)
    tx = cmd.create_team(a, x, "Lab")
    ty = cmd.create_team(b, y, "Lab")
    member = cmd.add_member(b, y, a.pk)
    return SimpleNamespace(op=op, a=a, b=b, x=x, y=y, tx=tx, ty=ty, member=member)


def test_independent_activation_and_data_retention(env):
    e = env
    assert {m.key for m in configuration(e.a, e.x) if m.enabled} == {"core"}
    assert set_enabled(e.a, e.x, BASE, True)
    describe(e.a, e.x, e.tx, "Описание А")
    original = TeamProfile.objects.get(pk=e.tx).updated_at
    assert not any(m.enabled for m in configuration(e.b, e.y) if m.key == BASE)
    with pytest.raises(PermissionDenied):
        entries(e.a, e.y)

    set_enabled(e.b, e.y, BASE, True)
    describe(e.b, e.y, e.ty, "Описание Б")
    with pytest.raises(PermissionDenied):
        describe(e.a, e.x, e.ty, "Чужая запись")
    assert set_enabled(e.a, e.x, BASE, False)
    with pytest.raises(PermissionDenied):
        entries(e.a, e.x)
    with pytest.raises(PermissionDenied):
        describe(e.a, e.x, e.tx, "Замена")
    assert entries(e.b, e.y)[0].description == "Описание Б"
    assert TeamProfile.objects.get(pk=e.tx).updated_at == original
    assert set_enabled(e.a, e.x, BASE, True)
    assert [row.description for row in entries(e.a, e.x)] == ["Описание А"]
    assert ModuleActivation.objects.count() == 2


def test_dependencies_and_idempotent_history(env):
    e = env
    with pytest.raises(ValidationError, match="Missing dependency"):
        set_enabled(e.a, e.x, EXPORT, True)
    assert not set_enabled(e.a, e.x, BASE, False)
    assert history(e.a, e.x) == ()
    set_enabled(e.a, e.x, BASE, True)
    assert not set_enabled(e.a, e.x, BASE, True)
    with pytest.raises(PermissionDenied):
        export_json(e.a, e.x)
    set_enabled(e.a, e.x, EXPORT, True)
    with pytest.raises(ValidationError, match="Missing dependency"):
        set_enabled(e.a, e.x, BASE, False)
    assert json.loads(export_json(e.a, e.x))[0]["id"] == str(e.tx)
    set_enabled(e.a, e.x, EXPORT, False)
    set_enabled(e.a, e.x, BASE, False)
    log = history(e.a, e.x)
    assert [(r.state.key, r.state.enabled) for r in log] == [
        (BASE, False), (EXPORT, False), (EXPORT, True), (BASE, True),
    ]
    assert all(r.actor == e.a.pk and r.state.version == "1.0.0" for r in log)
    assert history(e.a, e.x, offset=1, limit=2) == log[1:3]
    assert history(e.b, e.y) == ()
    assert AccessChange.objects.filter(action__startswith="module.").count() == 4


def test_roles_and_scoped_export(env):
    e = env
    for key in (BASE, EXPORT):
        set_enabled(e.b, e.y, key, True)
    describe(e.b, e.y, e.ty, "Разрешено")
    other = cmd.create_team(e.b, e.y, "Скрыто")
    describe(e.b, e.y, other, "Закрыто")
    assert json.loads(export_json(e.a, e.y)) == []
    cmd.set_team_member(e.b, e.y, e.ty, e.member, present=True)
    reader = cmd.create_role(e.b, e.y, "Читатель", {"teams.read": True}, team=e.ty)
    cmd.set_role(e.b, e.y, reader, e.member, assigned=True)
    assert json.loads(export_json(e.a, e.y)) == [
        {"id": str(e.ty), "name": "Lab", "description": "Разрешено"}
    ]
    with pytest.raises(PermissionDenied):
        describe(e.a, e.y, e.ty, "Изменено")
    with pytest.raises(ValidationError):
        cmd.create_role(e.b, e.y, "Обход", {"modules.manage": True})
    Membership.objects.filter(pk=e.member).update(active=False)
    with pytest.raises(PermissionDenied):
        export_json(e.a, e.y)


def test_no_admin_bypass_or_tenant_disclosure(env):
    e = env
    for actor, org in ((e.a, e.y), (e.b, e.x), (e.op, e.x),
                       (AnonymousUser(), e.x), (e.a, uuid4())):
        for query in (history, configuration):
            with pytest.raises(PermissionDenied):
                query(actor, org)
        for key in (BASE, "unknown"):
            with pytest.raises(PermissionDenied):
                set_enabled(actor, org, key, True)
    Organization.objects.filter(pk=e.x).update(archived_at=now())
    with pytest.raises(PermissionDenied):
        set_enabled(e.a, e.x, BASE, True)
    assert not ModuleActivation.objects.exists()


@pytest.mark.parametrize("key, value", [("core", False), ("unknown", False), (BASE, "false")])
def test_bad_input(env, key, value):
    with pytest.raises(ValidationError):
        set_enabled(env.a, env.x, key, value)
    assert not ModuleActivation.objects.exists()
    assert history(env.a, env.x) == ()


def test_incompatible_upgrade_fails_closed(env, settings):
    e = env
    set_enabled(e.a, e.x, BASE, True)
    set_enabled(e.a, e.x, EXPORT, True)
    settings.MODULE_CATALOG = tuple(
        Manifest(BASE, "2.0.0") if m.key == BASE else m for m in settings.MODULE_CATALOG
    )
    with pytest.raises(PermissionDenied):
        export_json(e.a, e.x)
    with pytest.raises(ValidationError, match="Incompatible"):
        set_enabled(e.a, e.x, EXPORT, True)
    assert set_enabled(e.a, e.x, EXPORT, False)
    require_module(e.a, e.x, BASE)
    assert history(e.a, e.x)[-1].state.version == "1.0.0"


def test_cycle(env, settings):
    settings.MODULE_CATALOG += (Manifest("loop", "1.0.0", (("loop", ">=1"),)),)
    with pytest.raises(ValidationError, match="cycle"):
        set_enabled(env.a, env.x, "loop", True)
    assert not ModuleActivation.objects.exists()


def test_log_failure_rolls_back_switch_and_audit(env, monkeypatch):
    def fail(**kwargs):
        raise IntegrityError("journal unavailable")

    monkeypatch.setattr(ModuleTransition.objects, "create", fail)
    with pytest.raises(IntegrityError):
        set_enabled(env.a, env.x, BASE, True)
    assert not ModuleActivation.objects.exists()
    assert not AccessChange.objects.filter(action__startswith="module.").exists()


def test_identical_timestamps_preserve_transition_order(env, monkeypatch):
    stamp = now()
    monkeypatch.setattr("django.utils.timezone.now", lambda: stamp)
    for key, enabled in ((BASE, True), (EXPORT, True), (EXPORT, False), (BASE, False)):
        set_enabled(env.a, env.x, key, enabled)
    assert list(ModuleTransition.objects.order_by("ordinal").values_list(
        "ordinal", flat=True,
    )) == [1, 2, 3, 4]
    assert [row.state.key for row in history(env.a, env.x)] == [BASE, EXPORT, EXPORT, BASE]
