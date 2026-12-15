import pytest
from django.test import Client

from core.activations import set_enabled
from core.identity.models import User
from core.organizations import commands as cmd

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("auth_config")]


@pytest.fixture
def space(verified):
    owner = User.objects.create_superuser("owner@example.org")
    verified(owner)
    user = User.objects.create_user("member@example.org", "Workspace-local-123")
    org = cmd.create_organization(owner, "Бюро", owner.pk)
    mid = cmd.add_member(owner, org, user.pk)
    team = cmd.create_team(owner, org, "Роботы")
    role = cmd.create_role(owner, org, "Просмотр", {"teams.read": True, "files.read": True})
    cmd.set_role(owner, org, role, mid, assigned=True)
    browser = Client()
    response = browser.post("/auth/login/", {
        "email": user.email, "password": "Workspace-local-123", "html": "1",
    })
    assert response.url == "/"
    return browser, owner, org, mid, team, role


def test_module_and_membership_rechecked(space):
    browser, owner, org, mid, team, role = space
    base = f"/w/{org}/"
    assert browser.get(base+"directory/").status_code == 404
    set_enabled(owner, org, "directory", True)
    resp = browser.get(base+"directory/")
    assert resp.status_code == 200 and "no-store" in resp["Cache-Control"]
    assert "Справочник" in browser.get(base+"search/").content.decode()
    set_enabled(owner, org, "directory", False)
    assert "Справочник" not in browser.get(base+"search/").content.decode()
    assert browser.get(base+"directory/").status_code == 404
    cmd.set_role(owner, org, role, mid, assigned=False)
    assert browser.get(base+f"teams/?team={team}").status_code == 404
    assert "Роботы" not in browser.get(base+"search/?q=роб").content.decode()
    cmd.remove_member(owner, org, mid)
    for section in ("overview", "teams", "search"):
        assert browser.get(base+section+"/").status_code == 404
    assert "Бюро" not in browser.get("/").content.decode()


def test_file_deny_and_foreign_workspace(space):
    browser, owner, org, mid, team, _ = space
    base = f"/w/{org}/"
    assert browser.get(base+"files/").status_code == 200
    deny = cmd.create_role(owner, org, "Запрет", {"files.read": False}, team=team)
    cmd.set_team_member(owner, org, team, mid, present=True)
    cmd.set_role(owner, org, deny, mid, assigned=True)
    assert browser.get(base+"files/").status_code == 404
    assert "Файлы" not in browser.get(base+"overview/").content.decode()
    assert browser.post(base+"teams/", {"name": "Запрещено"}).status_code == 404
    other = cmd.create_organization(owner, "Чужая организация", owner.pk)
    foreign = cmd.create_team(owner, other, "Скрытая")
    assert browser.get(base+f"teams/?team={foreign}").status_code == 404
    assert browser.get(f"/w/{other}/search/?q=Скрытая").status_code == 404
    assert "Чужая организация" not in browser.get(base+"overview/").content.decode()


def test_search_literal_and_expired_session(space):
    browser, _, org, *_ = space
    path = f"/w/{org}/search/"
    assert "Роботы" in browser.get(path, {"q": "РОБОТЫ"}).content.decode()
    assert "Роботы" not in browser.get(path, {"q": "Ро.*"}).content.decode()
    browser.post("/auth/logout/")
    assert browser.get(path, HTTP_HX_REQUEST="true")["HX-Redirect"] == "/auth/"
    assert browser.get("/").url == "/auth/"
