from datetime import timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from cryptography.fernet import Fernet
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.test import Client
from django.utils.timezone import now

from core.activations import set_enabled
from core.audit.services import verify_chain
from core.events.models import Outbox
from core.events.services import envelope, publish
from core.jobs.models import Job, Receipt
from core.identity.models import LoginSession, User
from core.organizations import commands as cmd
from core.organizations.models import AccessChange
from core.paging import Window
from modules.tasks import services as tasks
from core.jobs.worker import run_batch
from core.storage import services as storage
from core.storage.models import Blob, State
from modules.tasks.models import Task, Assignee, Revision
from modules.tasks import revisions, reviews
from modules.tasks.models import Acceptance, Review

pytestmark = pytest.mark.django_db


@pytest.fixture
def e(verified):
    owner = User.objects.create_superuser("owner@example.org")
    lead, first, second, peer = [User.objects.create_user(f"{n}@example.org") for n in range(4)]
    verified(owner, lead)
    org = cmd.create_organization(owner, "Бюро", owner.pk)
    other = cmd.create_organization(owner, "Другая", owner.pk)
    team = cmd.create_team(owner, org, "Проект")
    foreign = cmd.create_team(owner, other, "Проект")
    for scope, group in [(org, team), (other, foreign)]:
        set_enabled(owner, scope, "tasks", True)
        leader = cmd.create_role(owner, scope, "Руководитель",
                                 {"teams.manage": True, "teams.read": True}, team=group)
        reader = cmd.create_role(owner, scope, "Исполнитель", {"teams.read": True}, team=group)
        ids = []
        for user in (lead, first, second, peer):
            mid = cmd.add_member(owner, scope, user.pk)
            ids.append(mid)
            cmd.set_team_member(owner, scope, group, mid, present=True)
            cmd.set_role(owner, scope, leader if user == lead else reader, mid, assigned=True)
        if scope == org:
            boss, a, b, c = ids
    data = dict(team=team, title="Расчёт", expected_result="Таблица с погрешностями", assignees=[a, b])
    return SimpleNamespace(**locals())


def browser(user):
    client = Client(enforce_csrf_checks=True)
    client.force_login(user)
    LoginSession.objects.create(user=user, session_id=client.session.session_key, verified_at=now())
    client.defaults["HTTP_X_CSRFTOKEN"] = client.get("/api/v1/session/").json()["csrf"]
    return client


def test_access_and_events(e):
    pk = tasks.create(e.lead, e.org, **e.data)
    for user in (e.first, e.second, e.lead):
        info = tasks.detail(user, e.org, pk)
        assert info.expected_result == e.data["expected_result"]
        assert set(info.assignees) == {e.a, e.b}
    for user in (e.peer, e.owner):
        with pytest.raises(PermissionDenied):
            tasks.detail(user, e.org, pk)
        with pytest.raises(PermissionDenied):
            tasks.create(user, e.org, **e.data)
    assert AccessChange.objects.filter(target_id=pk, action="tasks.assigned").count() == 2
    assert Outbox.objects.filter(module="tasks", organization_id=e.org).count() == 3
    verify_chain(e.org)


def test_atomic_invalid_assignments_and_result(e):
    outsiders = [e.ids[1], e.boss, uuid4()]
    for outside in outsiders:
        with pytest.raises(PermissionDenied):
            tasks.create(e.lead, e.org, **dict(e.data, assignees=[e.a, outside]))
    for fields in ({"title": " "}, {"expected_result": "\n "}, {"expected_result": "x"*4001},
                   {"assignees": []}, {"assignees": [e.a, e.a]}):
        with pytest.raises(ValidationError):
            tasks.create(e.lead, e.org, **dict(e.data, **fields))
    assert not Task.objects.exists() and not Outbox.objects.filter(module="tasks").exists()


def test_filtered_before_count_and_lost_seat(e):
    pk = tasks.create(e.lead, e.org, **e.data)
    tasks.create(e.lead, e.org, **dict(e.data, assignees=[e.c]))
    window = Window(limit=1)
    assert tasks.listing(e.first, e.org, q="РАСЧ", window=window)[0].id == pk
    assert window.count == 1
    cmd.set_team_member(e.owner, e.org, e.team, e.a, present=False)
    cmd.set_team_member(e.owner, e.org, e.team, e.a, present=True)
    reader = cmd.create_role(e.owner, e.org, "Чтение", {"teams.read": True}, team=e.team)
    cmd.set_role(e.owner, e.org, reader, e.a, assigned=True)
    assert not tasks.listing(e.first, e.org)
    assert tasks.detail(e.second, e.org, pk).assignees == (e.b,)


def test_deny_and_fresh_factor(e):
    role = cmd.create_role(e.owner, e.org, "Запрет", {"teams.manage": False}, team=e.team)
    cmd.set_role(e.owner, e.org, role, e.boss, assigned=True)
    with pytest.raises(PermissionDenied):
        tasks.create(e.lead, e.org, **e.data)
    cmd.set_role(e.owner, e.org, role, e.boss, assigned=False)
    LoginSession.objects.filter(user=e.lead).update(verified_at=now()-timedelta(minutes=16))
    with pytest.raises(PermissionDenied):
        tasks.create(e.lead, e.org, **e.data)


def test_http_scope_and_activation(e):
    lead, peer, reader = map(browser, (e.lead, e.peer, e.first))
    path = f"/api/v1/organizations/{e.org}/tasks/"
    other = f"/api/v1/organizations/{e.other}/tasks/"
    ui = f"/w/{e.org}/"
    def post(client, **override):
        return client.post(path, dict(e.data, **override), content_type="application/json")
    assert post(peer).status_code == 404
    assert post(lead, team=e.foreign).status_code == 404
    assert post(lead, assignees=[e.a, e.ids[1]]).status_code == 404
    assert post(lead, expected_result=" ").status_code == 400
    response = post(lead)
    assert response.status_code == 201
    pk = UUID(response.json()["id"])
    assert reader.get(path+f"{pk}/").json()["expected_result"] == e.data["expected_result"]
    assert lead.get(other+f"{pk}/").status_code == 404
    assert lead.get(other).json()["count"] == 0
    assert peer.get(path).json()["count"] == 0
    assert peer.get(path+f"{pk}/").status_code == 404
    assert peer.get(ui+f"tasks/?task={pk}").status_code == 404
    assert "Расчёт" not in peer.get(ui+"search/?q=рас").content.decode()
    assert "Расчёт" in reader.get(ui+"search/?q=рас").content.decode()
    set_enabled(e.owner, e.org, "tasks", False)
    assert reader.get(path).status_code == post(lead).status_code == 404
    assert lead.get(other).status_code == 200
    assert "Задачи" not in reader.get(ui+"overview/").content.decode()
    set_enabled(e.owner, e.org, "tasks", True)
    assert reader.get(path).json()["count"] == 1


def test_database_boundary_and_rollback(e, monkeypatch):
    pk = tasks.create(e.lead, e.org, **e.data)
    with pytest.raises(IntegrityError), transaction.atomic():
        Task.objects.filter(pk=pk).update(team_id=e.foreign)
    with pytest.raises(IntegrityError), transaction.atomic():
        Assignee.objects.create(task_id=pk, member_id=e.ids[1])
    def fail(*args, **kwargs):
        raise RuntimeError
    monkeypatch.setattr(tasks, "record_change", fail)
    with pytest.raises(RuntimeError):
        tasks.create(e.lead, e.org, **e.data)
    assert Task.objects.count() == 1 and Assignee.objects.count() == 2


@pytest.fixture
def submitted_env(e, settings):
    settings.STORAGE_KEY = Fernet.generate_key()
    e.task = tasks.create(e.lead, e.org, **e.data)
    e.path = f"/api/v1/organizations/{e.org}/tasks/{e.task}/revisions/"
    e.files = []
    for org, team, members in ((e.org, e.team, [e.a, e.b, e.c]), (e.other, e.foreign, [e.ids[1]])):
        role = cmd.create_role(e.owner, org, "Файлы", {"files.read": True, "files.upload": True},
                               team=team)
        for mid, user in zip(members, (e.first, e.second, e.peer)):
            cmd.set_role(e.owner, org, role, mid, assigned=True)
            blob = storage.upload(user, org, team, SimpleUploadedFile("out.txt", b"result"))
            e.files.append(blob.id)
    run_batch(limit=100, seconds=10)
    assert Blob.objects.filter(state=State.READY).count() == 4
    return e


def test_revision_http_history_and_conflict(submitted_env):
    e = submitted_env
    first, second, peer = map(browser, (e.first, e.second, e.peer))
    def post(client, index, base):
        return client.post(e.path, {"result": "Итог", "evidence": e.files[index],
                                   "base_revision": base}, content_type="application/json")
    assert post(peer, 2, 0).status_code == peer.get(e.path).status_code == 404
    assert post(first, 1, 0).status_code == post(first, 3, 0).status_code == 404
    assert post(first, 0, 0).status_code == 201
    stale = post(second, 1, 0)
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "stale_revision"
    assert post(second, 1, 1).status_code == 201
    assert tasks.detail(e.first, e.org, e.task).revision == 2
    data = first.get(e.path+"?limit=1").json()
    assert data["count"] == 2 and data["results"][0]["number"] == 2
    assert data["results"][0]["evidence"] == str(e.files[1])
    assert browser(e.lead).get(e.path).json()["results"][0]["evidence"] is None
    assert Outbox.objects.filter(kind="tasks.submitted").count() == 2
    verify_chain(e.org)


def test_revision_quarantine_damage_and_revocation(submitted_env):
    e = submitted_env
    pending = revisions.upload(e.first, e.org, e.task, SimpleUploadedFile("pending.txt", b"wait"))
    def submit(pk):
        revisions.submit(e.first, e.org, e.task, result="Ответ", base_revision=0, evidence=pk)
    with pytest.raises(PermissionDenied):
        submit(pending.id)
    Blob.objects.filter(pk=e.files[0]).update(ciphertext=b"corrupt")
    with pytest.raises(PermissionDenied):
        submit(e.files[0])
    assert Blob.objects.get(pk=e.files[0]).state == State.DAMAGED
    run_batch(limit=100, seconds=10)
    deny = cmd.create_role(e.owner, e.org, "Нет файлов", {"files.read": False}, team=e.team)
    cmd.set_role(e.owner, e.org, deny, e.a, assigned=True)
    with pytest.raises(PermissionDenied):
        submit(pending.id)
    cmd.set_role(e.owner, e.org, deny, e.a, assigned=False)
    set_enabled(e.owner, e.org, "tasks", False)
    with pytest.raises(PermissionDenied):
        submit(pending.id)
    assert not Revision.objects.exists()


def test_revision_immutable_and_atomic(submitted_env, monkeypatch):
    e = submitted_env
    data = dict(base_revision=0, evidence=e.files[0], result="Вывод")
    with pytest.raises(ValidationError):
        revisions.submit(e.first, e.org, e.task, **dict(data, result=" "))
    with pytest.raises(PermissionDenied):
        revisions.submit(e.lead, e.org, e.task, **data)
    with monkeypatch.context() as patch:
        def fail(*args, **kwargs):
            raise RuntimeError
        patch.setattr(revisions, "record_change", fail)
        with pytest.raises(RuntimeError):
            revisions.submit(e.first, e.org, e.task, **data)
        assert not Revision.objects.exists()
    row = revisions.submit(e.first, e.org, e.task, **data)
    with pytest.raises(IntegrityError), transaction.atomic():
        Revision.objects.filter(pk=row.id).update(result="Изменено")
    with pytest.raises(IntegrityError), transaction.atomic():
        Revision.objects.filter(pk=row.id).delete()
    with pytest.raises(IntegrityError), transaction.atomic():
        Revision.objects.create(task_id=e.task, number=2, result="Подмена",
                                assignment=Assignee.objects.get(member_id=e.a),
                                evidence_id=e.files[3], sha256=row.sha256)
    cmd.set_team_member(e.owner, e.org, e.team, e.a, present=False)
    with pytest.raises(PermissionDenied):
        revisions.history(e.first, e.org, e.task)
    assert revisions.history(e.second, e.org, e.task)[0].id == row.id


@pytest.fixture
def reviewed_env(submitted_env, verified):
    e = submitted_env
    verified(e.peer)
    e.rev = revisions.submit(e.first, e.org, e.task, base_revision=0, evidence=e.files[0], result="Итог")
    reviews.assign(e.lead, e.org, e.task, e.c)
    e.root = e.path.removesuffix("revisions/")
    return e


def test_reviewer_only_and_http_decision(reviewed_env):
    e = reviewed_env
    lead, reviewer, executor = map(browser, (e.lead, e.peer, e.first))
    def post(client, route, **data):
        return client.post(e.root+route+"/", dict(revision=1, **data), content_type="application/json")
    for member in [e.a, e.b, e.ids[3], e.boss]:
        with pytest.raises(PermissionDenied):
            reviews.assign(e.lead, e.org, e.task, member)
    for client in (executor, lead, browser(e.owner)):
        assert post(client, "reviews", passed=True, explanation="OK").status_code == 404
    assert post(reviewer, "acceptance", review=uuid4()).status_code == 409
    assert post(reviewer, "reviews", passed=True, explanation=" ").status_code == 400
    result = post(reviewer, "reviews", passed=True, explanation="Все значения в пределах допуска.")
    assert result.status_code == 201
    check = result.json()["id"]
    assert post(executor, "acceptance", review=check).status_code == 404
    assert post(reviewer, "acceptance", review=check).status_code == 201
    assert post(reviewer, "acceptance", review=check).status_code == 409
    assert lead.get(e.root).json()["accepted"] is True
    assert executor.post(e.path, {"base_revision": 1, "result": "Заново", "evidence": e.files[0]},
                         content_type="application/json").status_code == 409
    with pytest.raises(ValidationError):
        revisions.submit(e.first, e.org, e.task, base_revision=1, evidence=e.files[0], result="Заново")
    assert AccessChange.objects.filter(action="tasks.accepted", related_id=e.rev.id).count() == 1
    assert Outbox.objects.filter(kind="tasks.accepted", organization_id=e.org).count() == 1
    assert not Outbox.objects.filter(kind="tasks.accepted", organization_id=e.other).exists()
    assert reviewer.get(e.root.replace(str(e.org), str(e.other))+"reviews/").status_code == 404
    verify_chain(e.org)


def test_failed_stale_or_reassigned_checks(reviewed_env):
    e = reviewed_env
    def check(passed):
        return reviews.check(e.peer, e.org, e.task, revision=1, passed=passed, explanation="Вывод")
    def blocked(row):
        with pytest.raises(ValidationError):
            reviews.accept(e.peer, e.org, e.task, revision=1, review=row.id)
    first = check(True)
    negative = check(False)
    blocked(first)
    blocked(negative)
    fresh = check(True)
    cmd.set_team_member(e.owner, e.org, e.team, e.c, present=False)
    with pytest.raises(PermissionDenied):
        reviews.accept(e.peer, e.org, e.task, revision=1, review=fresh.id)
    cmd.set_team_member(e.owner, e.org, e.team, e.c, present=True)
    role = cmd.create_role(e.owner, e.org, "Рецензент", {"teams.read": True, "files.read": True}, team=e.team)
    cmd.set_role(e.owner, e.org, role, e.c, assigned=True)
    reviews.assign(e.lead, e.org, e.task, e.c)
    blocked(fresh)
    new = check(True)
    revisions.submit(e.second, e.org, e.task, base_revision=1, evidence=e.files[1], result="Новая")
    blocked(new)
    with pytest.raises(ValidationError):
        reviews.accept(e.peer, e.org, e.task, revision=2, review=new.id)
    assert not Acceptance.objects.exists()


def test_acceptance_rechecks_permissions_and_integrity(reviewed_env):
    e = reviewed_env
    check = reviews.check(e.peer, e.org, e.task, revision=1, passed=True, explanation="Проверено")
    def blocked():
        with pytest.raises(PermissionDenied):
            reviews.accept(e.peer, e.org, e.task, revision=1, review=check.id)
    set_enabled(e.owner, e.org, "tasks", False)
    blocked()
    set_enabled(e.owner, e.org, "tasks", True)
    LoginSession.objects.filter(user=e.peer).update(verified_at=now()-timedelta(minutes=16))
    blocked()
    LoginSession.objects.filter(user=e.peer).update(verified_at=now())
    deny = cmd.create_role(e.owner, e.org, "Запрет", {"files.read": False}, team=e.team)
    cmd.set_role(e.owner, e.org, deny, e.c, assigned=True)
    blocked()
    cmd.set_role(e.owner, e.org, deny, e.c, assigned=False)
    Blob.objects.filter(pk=e.files[0]).update(ciphertext=b"corrupt")
    blocked()
    assert Blob.objects.get(pk=e.files[0]).state == State.DAMAGED
    assert not Outbox.objects.filter(kind="tasks.accepted").exists()


def test_acceptance_rollback_and_immutability(reviewed_env, monkeypatch):
    e = reviewed_env
    row = reviews.check(e.peer, e.org, e.task, revision=1, passed=True, explanation="Сверено")
    with monkeypatch.context() as patch:
        def fail(**kwargs):
            raise RuntimeError
        patch.setattr(Acceptance.objects, "create", fail)
        with pytest.raises(RuntimeError):
            reviews.accept(e.peer, e.org, e.task, revision=1, review=row.id)
    assert not AccessChange.objects.filter(action="tasks.accepted").exists()
    assert not Outbox.objects.filter(kind="tasks.accepted").exists()
    reviews.accept(e.peer, e.org, e.task, revision=1, review=row.id)
    with pytest.raises(IntegrityError), transaction.atomic():
        Acceptance.objects.all().delete()
    with pytest.raises(IntegrityError), transaction.atomic():
        Review.objects.filter(pk=row.id).update(passed=False)


def accept_for_metrics(e, task):
    if task != e.task:
        revisions.submit(e.first, e.org, task, base_revision=0, evidence=e.files[0], result="Сдано")
        reviews.assign(e.lead, e.org, task, e.c)
    check = reviews.check(e.peer, e.org, task, revision=1, passed=True, explanation="Сверено")
    return reviews.accept(e.peer, e.org, task, revision=1, review=check.id)


@pytest.fixture
def report(reviewed_env):
    e = reviewed_env
    e.change = accept_for_metrics(e, e.task)
    e.stamp = Acceptance.objects.get(task_id=e.task).created_at
    e.period = {"start": (e.stamp-timedelta(days=1)).isoformat(),
                "end": (e.stamp+timedelta(microseconds=1)).isoformat()}
    root = f"/api/v1/organizations/{e.org}/"
    e.source = root+"sources/tasks.acceptances/"
    e.metric = root+"metrics/accepted_count/"
    return e


def test_metric_replayed_outbox_and_period(report, monkeypatch):
    e = report
    monkeypatch.setattr("modules.tasks.metrics.now", lambda: e.stamp+timedelta(seconds=1))
    client = browser(e.lead)
    before = client.get(e.metric, e.period)
    assert before.status_code == 200 and "no-store" in before["Cache-Control"]
    data = before.json()
    assert data["value"] == 1 and data["complete"] is True
    assert data["formula_version"] == "1.0.0" and data["unit"] == "tasks"
    assert data["sources"] == [{"object_id": str(e.task), "revision": 1}]
    run_batch(limit=100, seconds=10)
    event = Outbox.objects.get(pk=e.change)
    with transaction.atomic():
        assert not publish(envelope(event), module="tasks")
    Outbox.objects.filter(pk=e.change).update(dispatched_at=None)
    Job.objects.filter(event=event).update(state="ready")
    assert run_batch(limit=100, seconds=10)["dispatched"] == 1
    assert Receipt.objects.filter(job__event=event).count() == 1
    assert client.get(e.metric, e.period).json() == data
    assert client.get(e.metric, dict(e.period, end=e.stamp.isoformat())).json()["value"] == 0
    future = dict(start=e.stamp.isoformat(), end=(now()+timedelta(days=1)).isoformat())
    result = client.get(e.metric, future).json()
    assert result["value"] == 1 and result["complete"] is False
    for bad in [{}, dict(e.period, start=e.period["end"]), dict(e.period, start="2026-01-01"),
                dict(e.period, start="junk"), dict(e.period, end=e.period["start"])]:
        assert client.get(e.metric, bad).status_code == 400


def test_metric_and_source_permission_matrix(report):
    e = report
    for client, expected in [(Client(), 401), (browser(e.peer), 404), (browser(e.owner), 404)]:
        assert client.get(e.metric, e.period).status_code == expected
        assert client.get(e.source).status_code == expected
    task = tasks.create(e.lead, e.org, **dict(e.data, title="Личная задача", assignees=[e.a]))
    accept_for_metrics(e, task)
    tasks.create(e.lead, e.org, **e.data)
    period = dict(e.period, end=(now()+timedelta(seconds=1)).isoformat())
    for user, count in [(e.lead, 2), (e.first, 2), (e.second, 1)]:
        client = browser(user)
        metric = client.get(e.metric, period).json()
        rows = client.get(e.source, period).json()["rows"]
        assert metric["value"] == len(rows) == count
        assert [row["reference"] for row in rows] == metric["sources"]
        if user == e.second:
            assert "Личная задача" not in str(rows)
    lead = browser(e.lead)
    def foreign(path):
        return path.replace(str(e.org), str(e.other))
    assert lead.get(foreign(e.metric), period).json()["value"] == 0
    assert lead.get(foreign(e.source)).json()["rows"] == []
    set_enabled(e.owner, e.org, "tasks", False)
    assert lead.get(e.metric, period).status_code == lead.get(e.source).status_code == 404
    set_enabled(e.owner, e.org, "tasks", True)
    assert lead.get(e.metric, period).json()["value"] == 2
    LoginSession.objects.filter(user=e.lead).update(verified_at=now()-timedelta(minutes=16))
    assert lead.get(e.metric, period).status_code == lead.get(e.source).status_code == 404


def test_decision_projection_snapshot_and_revoked_cursor(report):
    e = report
    client = browser(e.first)
    task = tasks.create(e.lead, e.org, **e.data)
    accept_for_metrics(e, task)
    params = {"fields": "title,accepted_at", "limit": 1}
    page = client.get(e.source, params).json()
    assert page["fields"]["team_id"] == "uuid"
    assert len(page["rows"]) == 1 and page["rows"][0]["reference"]["object_id"] == str(task)
    assert set(page["rows"][0]["values"]) == {"title", "accepted_at"}
    token = page["next_cursor"]
    assert token
    params.update(cursor=token)
    accept_for_metrics(e, tasks.create(e.lead, e.org, **e.data))
    tail = client.get(e.source, params).json()
    assert tail["snapshot"] == page["snapshot"] and tail["next_cursor"] is None
    assert tail["rows"][0]["reference"]["object_id"] == str(e.task)
    for bad in [dict(params, fields="title"), dict(params, limit=2), dict(params, cursor=token+"a"),
                {"fields": "result"}, {"fields": "title,title"}, {"limit": 101},
                {"start": e.period["start"]}, dict(params, **e.period)]:
        assert client.get(e.source, bad).status_code == 400
    assert browser(e.second).get(e.source, params).status_code == 400
    lead = browser(e.lead)
    lead_token = lead.get(e.source, {"limit": 1}).json()["next_cursor"]
    foreign = e.source.replace(str(e.org), str(e.other))
    assert lead.get(foreign, {"cursor": lead_token, "limit": 1}).status_code == 400
    cmd.set_team_member(e.owner, e.org, e.team, e.a, present=False)
    assert client.get(e.source, params).status_code == 404
    assert client.get(e.metric, e.period).status_code == 404


def test_agent_scopes_and_tenant_boundary(e):
    task = tasks.create(e.lead, e.org, **e.data)
    hidden = tasks.create(e.lead, e.org, **e.data)
    foreign = tasks.create(e.lead, e.other, **dict(e.data, team=e.foreign, assignees=[e.ids[1]]))
    path = f"/api/v1/organizations/{e.org}/agent-grants/"
    root = "/api/v1/agent/"
    owner = browser(e.first)
    def issue(ids, scopes=("tasks.list", "tasks.get")):
        return owner.post(path, {"task_ids": ids, "scopes": scopes}, content_type="application/json")
    assert issue([task, foreign]).status_code == 404
    assert issue([task], ["tasks.create"]).status_code == 400
    assert issue([task, task]).status_code == 400
    assert owner.get(root+"tasks/").status_code == 401
    result = issue([task])
    assert result.status_code == 201 and "no-store" in result["Cache-Control"]
    grant = result.json()
    agent = Client(HTTP_AUTHORIZATION="Bearer "+grant["token"])
    assert grant["token"] not in owner.get(path).content.decode()
    assert agent.get(path).status_code == 401
    assert agent.get(root+"tasks/").json()["tasks"] == [
        {"id": str(task), "title": e.data["title"], "revision": 0, "accepted": False}]
    assert agent.get(root+f"tasks/{task}/").json()["expected_result"] == e.data["expected_result"]
    assert agent.get(root+"tasks/?org="+str(e.other)).status_code == 400
    assert agent.post(root+"tasks/").status_code == 405
    for pk in [hidden, foreign, uuid4()]:
        assert agent.get(root+f"tasks/{pk}/").status_code == 404
    url = path+grant["id"]+"/"
    assert browser(e.second).delete(url).status_code == 404
    assert owner.delete(url+"scopes/tasks.get/").status_code == 204
    assert agent.get(root+f"tasks/{task}/").status_code == 404
    assert agent.get(root+"scopes/").json()["scopes"] == ["tasks.list"]
    assert owner.get(path).json()[0]["remaining"] == 58
    assert owner.delete(url).status_code == 204
    assert agent.get(root+"tasks/").status_code == 401
    assert AccessChange.objects.filter(organization=e.org, action="agent.tasks.get").count() == 1
    verify_chain(e.org)


def test_agent_revocation_budget_and_expiry(e):
    from delegations.models import Grant

    task = tasks.create(e.lead, e.org, **e.data)
    user = browser(e.first)
    path = f"/api/v1/organizations/{e.org}/agent-grants/"
    def issue():
        grant = user.post(path, {"task_ids": [task], "scopes": ["tasks.get"]},
                          content_type="application/json").json()
        return Client(HTTP_AUTHORIZATION="Bearer "+grant["token"]), Grant.objects.filter(pk=grant["id"])
    url = f"/api/v1/agent/tasks/{task}/"
    agent, grant = issue()
    grant.update(remaining=1)
    assert agent.get(url).status_code == 200 and agent.get(url).status_code == 401
    agent, grant = issue()
    grant.update(expires_at=now()-timedelta(seconds=1))
    assert agent.get(url).status_code == 401
    agent, grant = issue()
    set_enabled(e.owner, e.org, "tasks", False)
    assert agent.get(url).status_code == 404
    set_enabled(e.owner, e.org, "tasks", True)
    cmd.set_team_member(e.owner, e.org, e.team, e.a, present=False)
    assert agent.get(url).status_code == 404
    user.logout()
    assert agent.get(url).status_code == 401
