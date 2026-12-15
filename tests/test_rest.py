from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import pyotp
import pytest
import yaml
from cryptography.fernet import Fernet
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.utils.timezone import now
from drf_spectacular.validation import validate_schema

from core.identity.models import LoginSession, User
from core.jobs.worker import run_batch
from core.organizations import commands as cmd
from core.organizations.models import Team

pytestmark = pytest.mark.django_db
V = "/api/v1/"
ORGS = V + "organizations/"
PASSWORD = "test-2875-development"


def browser(user=None):
    client = Client(enforce_csrf_checks=True)
    if user:
        client.force_login(user)
        LoginSession.objects.create(user=user, session_id=client.session.session_key, verified_at=now())
    client.defaults["HTTP_X_CSRFTOKEN"] = client.get(V + "session/").json()["csrf"]
    return client


def post(client, url, **data):
    return client.post(url, data, content_type="application/json")


def put(client, url, **data):
    return client.put(url, data, content_type="application/json")


def error(response, status, code):
    assert response.status_code == status, response.content[:200]
    detail = response.json()["error"]
    assert detail["code"] == code
    assert UUID(detail["request_id"]) == UUID(response["X-Request-ID"])
    assert "no-store" in response["Cache-Control"]
    assert isinstance(detail["fields"], dict)
    return {k: v for k, v in detail.items() if k != "request_id"}


@pytest.fixture
def env(verified):
    a, b = [User.objects.create_superuser(f"{key}@example.org") for key in ("alice", "bob")]
    reader = User.objects.create_user("reader@example.org")
    verified(a, b)
    x = cmd.create_organization(a, "Alpha", a.pk)
    y = cmd.create_organization(b, "Secret", b.pk)
    one, two, hidden = [cmd.create_team(a, x, name) for name in ("Lab A", "Lab B", "Lab Secret")]
    other = cmd.create_team(b, y, "Other Secret")
    mid = cmd.add_member(a, x, reader.pk)
    for team in (one, two):
        cmd.set_team_member(a, x, team, mid, present=True)
        role = cmd.create_role(a, x, str(team), {"teams.read": True}, team=team)
        cmd.set_role(a, x, role, mid, assigned=True)
    return SimpleNamespace(a=a, b=b, reader=reader, admin=browser(a), guest=browser(reader),
                           x=x, y=y, root=f"{ORGS}{x}/", foreign=f"{ORGS}{y}/",
                           one=one, two=two, hidden=hidden, other=other, mid=mid)


def test_real_login_csrf_totp_and_logout(auth_config):
    admin = User.objects.create_superuser("operator@example.org", PASSWORD)
    client = Client(enforce_csrf_checks=True)
    error(client.get(ORGS), 401, "authentication_required")
    credentials = {"email": admin.email, "password": PASSWORD}
    error(post(client, V + "session/login/", **credentials), 403, "forbidden")
    client = browser()
    assert post(client, V + "session/login/", **credentials).json() == {"step": "email"}
    error(client.get(ORGS), 401, "authentication_required")
    result = post(client, V + "session/setup/", token=mail.outbox[-1].body.splitlines()[-1])
    secret = result.json()["secret"]
    error(post(client, V + "session/verify/", code="bad"), 403, "forbidden")
    assert post(client, V + "session/verify/", code=pyotp.TOTP(secret).now()).json()["step"] == "authenticated"
    error(post(client, ORGS, name="Test", administrator_id=str(admin.pk)), 403, "forbidden")
    client.defaults["HTTP_X_CSRFTOKEN"] = client.get(V + "session/").json()["csrf"]
    result = post(client, ORGS, name="Test", administrator_id=str(admin.pk))
    assert result.status_code == 201
    assert client.get(ORGS).json()["results"] == [{"name": "Test", "id": result.json()["id"]}]
    assert client.get(V + "sessions/").json()["count"] == 1
    assert post(client, V + "session/logout/").status_code == 204
    error(client.get(ORGS), 401, "authentication_required")


def test_isolated_pages_and_role_revocation(env):
    e = env
    assert e.guest.get(e.root).json()["name"] == "Alpha"
    error(e.guest.get(e.root + f"teams/{e.hidden}/"), 404, "not_found")
    assert e.guest.get(ORGS).json()["count"] == 1
    assert e.guest.get(ORGS + "?q=Secret").json()["count"] == 0
    url = e.root + "teams/"
    part = e.guest.get(url + "?q=Lab&limit=1").json()
    assert part["count"] == 2 and part["results"][0]["id"] == str(e.one)
    second = e.guest.get(part["next"]).json()
    assert second["next"] is None and second["results"][0]["id"] == str(e.two)
    assert e.guest.get(second["previous"]).json() == part
    assert e.guest.get(url + "?q=Secret").json()["count"] == 0
    assert e.guest.get(url + str(e.one) + "/members/").json()["count"] == 1
    error(e.guest.get(url + str(e.hidden) + "/members/"), 404, "not_found")
    error(e.guest.get(e.root + "members/"), 404, "not_found")
    error(post(e.guest, url, name="No"), 404, "not_found")
    assert e.admin.delete(e.root + f"members/{e.mid}/").status_code == 204
    error(e.guest.get(url), 404, "not_found")
    assert e.guest.get(ORGS).json()["count"] == 0


def test_foreign_endpoints_hide_existence_even_from_superuser(env):
    e = env
    for route in ("teams/", "members/", "audit/", "roles/", "modules/", "objects/",
                  "directory/", f"teams/{e.other}/files/"):
        foreign = error(e.admin.get(e.foreign + route), 404, "not_found")
        assert foreign == error(e.admin.get(f"{ORGS}{uuid4()}/{route}"), 404, "not_found")
    error(post(e.admin, e.foreign + "teams/", name="Intrusion"), 404, "not_found")
    error(put(e.admin, e.root + f"teams/{e.other}/members/{e.mid}/"), 404, "not_found")
    assert not Team.objects.filter(name="Intrusion").exists()


def test_validation_and_errors(env):
    e = env
    url = e.root + "teams/"
    for query in ("?limit=101", "?offset=-1", "?q=a&q=b", "?org=wrong", "?limit=0"):
        error(e.admin.get(url + query), 400, "invalid_input")
    error(post(e.admin, url, name="Attack", organization=str(e.y)), 400, "invalid_input")
    error(post(e.admin, url, name="Lab A"), 409, "conflict")
    error(e.admin.post(url, "{bad", content_type="application/json"), 400, "invalid_input")
    error(e.admin.post(url, "a", content_type="text/plain"), 415, "unsupported_media_type")
    error(e.admin.post(url, "x" * 70000, content_type="application/json"), 413, "too_large")
    error(e.admin.delete(url), 405, "method_not_allowed")
    error(e.admin.get("/api/v2/organizations/"), 404, "not_found")
    error(e.admin.get(V + "organizations/bad/"), 404, "not_found")
    error(e.admin.get(url, HTTP_ACCEPT="text/html"), 406, "not_acceptable")


def test_admin_roles_and_audit_trace(env):
    e = env
    url = e.root + "roles/"
    error(post(e.guest, url, name="admin", rules={"roles.manage": True}), 404, "not_found")
    error(post(e.admin, url, name="Unsafe", rules={"roles.manage": True}), 400, "invalid_input")
    error(post(e.admin, url, name="Unsafe", rules={"teams.read": "false"}), 400, "invalid_input")
    result = post(e.admin, url, name="Directory", rules={"members.read": True})
    pk = result.json()["id"]
    assert e.admin.get(url + "?q=Directory").json()["results"][0]["rules"] == {"members.read": True}
    grant = url + f"{pk}/members/{e.mid}/"
    assert put(e.admin, grant).status_code == 204
    assert e.guest.get(e.root + "members/?q=reader").json()["count"] == 1
    trace = result["X-Request-ID"]
    log = e.admin.get(e.root + f"audit/?correlation={trace}&action=role.created").json()
    assert log["count"] == 1 and log["results"][0]["target"] == pk
    error(e.guest.get(e.root + "audit/"), 404, "not_found")
    assert e.admin.delete(grant).status_code == 204
    error(e.guest.get(e.root + "members/"), 404, "not_found")
    LoginSession.objects.filter(user=e.a).update(verified_at=now()-timedelta(minutes=17))
    error(e.admin.get(url), 404, "not_found")
    error(post(e.admin, e.root + "teams/", name="Expired"), 404, "not_found")


def test_modules_and_directory(env):
    e = env
    url = e.root + "modules/"
    directory = e.root + "directory/"
    error(e.guest.get(directory), 404, "not_found")
    error(put(e.admin, url + "directory_export/", enabled=True), 409, "invalid_module_graph")
    assert put(e.admin, url + "directory/", enabled=True).status_code == 204
    assert e.admin.get(url + "?enabled=true").json()["count"] == 2
    assert e.admin.get(e.root + "module-history/").json()["count"] == 1
    assert put(e.admin, directory + f"{e.one}/", description="OK").status_code == 204
    assert e.guest.get(directory + "?limit=1").json()["results"][0]["description"] == "OK"
    assert e.guest.get(directory).json()["count"] == 2
    error(e.guest.get(directory + "export/"), 404, "not_found")
    assert put(e.admin, url + "directory_export/", enabled=True).status_code == 204
    download = e.guest.get(directory + "export/")
    assert len(download.json()) == 2 and b"Secret" not in download.content
    assert put(e.admin, url + "directory_export/", enabled=False).status_code == 204
    assert put(e.admin, url + "directory/", enabled=False).status_code == 204
    error(e.guest.get(directory), 404, "not_found")


def test_objects_and_edges(env):
    e = env
    url = e.root + "objects/"
    def register(team):
        return post(e.admin, url, team=str(team), local_id=str(team), kind="core.team")
    a, b, hidden = [register(t).json()["ref"]["object_id"] for t in (e.one, e.two, e.hidden)]
    error(register(e.other), 404, "not_found")
    assert e.guest.get(url + "?kind=core.team").json()["count"] == 2
    assert e.guest.get(url + f"?team={e.hidden}").json()["count"] == 0
    error(e.guest.get(url + hidden + "/"), 404, "not_found")
    links = url + a + "/links/"
    assert post(e.admin, links, target=b, kind="depends_on").status_code == 200
    assert post(e.admin, links, target=hidden, kind="uses").status_code == 200
    assert e.guest.get(links).json()["count"] == 1
    assert e.guest.get(links + "?kind=uses").json()["count"] == 0
    error(post(e.admin, url + b + "/links/", target=a, kind="depends_on"), 409, "cycle")
    error(post(e.admin, url + a + "/archive/", revision=2), 409, "stale_revision")
    assert post(e.admin, url + a + "/archive/", revision=1).status_code == 200
    error(e.guest.get(url + a + "/"), 404, "not_found")
    assert e.admin.get(e.root + f"teams/{e.one}/archive/").json()["count"] == 1
    assert post(e.admin, url + a + "/restore/", revision=2).status_code == 200


def test_private_file_http(env, settings):
    settings.STORAGE_KEY = Fernet.generate_key()
    e = env
    url = e.root + f"teams/{e.one}/files/"
    result = e.admin.post(url, {"file": SimpleUploadedFile("lab.txt", b"sample")})
    assert result.status_code == 202
    path = url + result.json()["id"] + "/"
    error(e.admin.get(path), 404, "not_found")
    run_batch(limit=100, seconds=10)
    assert e.admin.get(url + "?q=lab").json()["count"] == 1
    assert e.admin.get(path, HTTP_ACCEPT="application/octet-stream").content == b"sample"
    error(e.guest.get(path, HTTP_ACCEPT="application/octet-stream"), 404, "not_found")
    error(e.admin.get(path.replace(str(e.one), str(e.two))), 404, "not_found")
    error(e.admin.get(path.replace(str(e.x), str(e.y))), 404, "not_found")


def test_schema_matches_snapshot(env):
    error(Client().get(V + "schema/"), 401, "authentication_required")
    response = env.admin.get(V + "schema/", HTTP_ACCEPT="application/json")
    assert response.status_code == 200
    schema = response.json()
    validate_schema(schema)
    snapshot = yaml.safe_load((Path(__file__).parents[1] / "docs/openapi.yaml").read_text(encoding="utf-8"))
    assert schema == snapshot
    assert schema["components"]["securitySchemes"]["cookieAuth"]["in"] == "cookie"
    assert schema["paths"][ORGS]["get"]["security"] == [{"cookieAuth": []}]
    assert all(path.startswith(V) for path in schema["paths"])
    assert str(env.x) not in response.content.decode()


def test_api_index_and_redacted_failure(env, monkeypatch, caplog):
    from core.organizations import services

    assert Client().get(V).json() == {
        "version": "v1", "session": V + "session/", "organizations": ORGS, "schema": V + "schema/",
    }

    def broken(*args, **kwargs):
        raise RuntimeError("sensitive exception text")

    monkeypatch.setattr(services, "teams", broken)
    response = env.admin.get(env.root + "teams/")
    error(response, 500, "internal_error")
    assert b"sensitive exception text" not in response.content
    assert "sensitive exception text" not in caplog.text


def test_invitation_and_reset_over_api(env, auth_config, django_capture_on_commit_callbacks):
    e = env
    email = "invitee@example.org"
    url = e.root + "invitations/"
    error(post(e.guest, url, email=email), 404, "not_found")
    with django_capture_on_commit_callbacks(execute=True):
        assert post(e.admin, url, email=email).status_code == 202
    token = mail.outbox[-1].body.splitlines()[-1]
    guest = browser()
    assert post(guest, V + "invitations/accept/", token=token, password=PASSWORD).status_code == 204
    error(post(guest, V + "invitations/accept/", token=token, password=PASSWORD), 403, "forbidden")
    assert post(guest, V + "session/login/", email=email, password=PASSWORD).status_code == 200
    assert guest.get(ORGS).json()["results"] == [{"id": str(e.x), "name": "Alpha"}]
    recovery = browser()
    with django_capture_on_commit_callbacks(execute=True):
        assert post(recovery, V + "password/reset/", email=email).status_code == 202
    code = mail.outbox[-1].body.splitlines()[-1]
    assert post(recovery, V + "password/confirm/", token=code, password=PASSWORD+"2").status_code == 204
    error(guest.get(ORGS), 401, "authentication_required")
