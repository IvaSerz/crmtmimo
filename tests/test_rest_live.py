"""Use a socket, a cookie jar and real password authentication on pytest's isolated DB."""
import json
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

from core.identity.models import User
from core.organizations.models import Assignment, Membership, Organization, Role, Rule, Team


def test_http_session_and_two_tenants(live_server):
    password = "local-http-test-8562"
    user = User.objects.create_user("reader@example.org", password)
    ours = Organization.objects.create(name="Visible")
    other = Organization.objects.create(name="Hidden")
    member = Membership.objects.create(organization=ours, user=user)
    role = Role.objects.create(organization=ours, name="Reader")
    Rule.objects.create(role=role, action="teams.read", allow=True)
    Assignment.objects.create(member=member, role=role)
    team = Team.objects.create(organization=ours, name="Visible team")
    foreign = Team.objects.create(organization=other, name="Hidden team")
    http = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

    def request(path, data=None, csrf=None, expected=200):
        headers = {"Accept": "application/json"}
        if csrf:
            headers.update({"Content-Type": "application/json", "X-CSRFToken": csrf})
        req = Request(live_server.url + "/api/v1/" + path,
                      json.dumps(data).encode() if data is not None else None, headers)
        try:
            result = http.open(req, timeout=5)
        except HTTPError as exc:
            result = exc
        with result:
            assert result.status == expected
            assert "no-store" in result.headers["Cache-Control"]
            return json.load(result)

    request("organizations/", expected=401)
    csrf = request("session/")["csrf"]
    assert request("session/login/", {"email": user.email, "password": password}, csrf)["step"] == "authenticated"
    assert request("organizations/")["count"] == 1
    assert request(f"organizations/{ours.pk}/teams/{team.pk}/")["id"] == str(team.pk)
    for org in (ours, other):
        response = request(f"organizations/{org.pk}/teams/{foreign.pk}/", expected=404)
        assert response["error"]["code"] == "not_found"
        assert foreign.name not in str(response)
    member.active = False
    member.save()
    request(f"organizations/{ours.pk}/teams/", expected=404)
    assert request("organizations/")["count"] == 0
