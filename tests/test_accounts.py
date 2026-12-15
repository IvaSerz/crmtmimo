from datetime import timedelta
from uuid import uuid4

import pyotp
import pytest
from django.contrib.auth.models import Permission
from django.core import mail
from django.core.exceptions import PermissionDenied
from django.test import Client
from django.utils.timezone import now

from core.accounts.models import BackupCode, Device, Ticket
from core.identity.models import LoginSession, User
from core.organizations import commands
from core.organizations.models import Membership, Organization

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("auth_config")]
PASSWORD = "local-testing-only-85.abc"
NEW = "new-local-secret-95.abc"


def post(client, route, **fields):
    return client.post(f"/auth/{route}/", fields)


def login(client, user, password=PASSWORD, **kwargs):
    return post(client, "login", email=user.email.upper(), password=password, **kwargs)


def token():
    return mail.outbox[-1].body.splitlines()[-1]


def enroll(client, user, optional=False):
    response = login(client, user, enroll="1" if optional else "0")
    assert response.json() == {"step": "email"}
    assert "_auth_user_id" not in client.session
    assert post(client, "setup", token="wrong").status_code == 403
    response = post(client, "setup", token=token())
    secret = response.json()["secret"]
    assert secret not in str(dict(client.session))
    assert post(client, "verify", code="invalid").status_code == 403
    assert client.get("/auth/sessions/").status_code == 401
    result = post(client, "verify", code=pyotp.TOTP(secret).now()).json()
    assert result["step"] == "authenticated"
    assert len(result["backup_codes"]) == 8
    assert secret.encode() not in bytes(Device.objects.get(user=user).ciphertext)
    return secret, result["backup_codes"]


@pytest.mark.parametrize("kind", ["staff", "superuser", "operator"])
def test_mandatory_factor(client, kind):
    user = User.objects.create_user("test@example.org", PASSWORD, is_staff=kind == "staff",
                                    is_superuser=kind == "superuser")
    if kind == "operator":
        user.user_permissions.add(Permission.objects.get(codename="add_organization"))
    assert login(client, user).json() == {"step": "email"}
    assert post(client, "verify", code="123456").status_code == 403
    assert client.get("/auth/session/").json()["authenticated"] is False
    assert not LoginSession.objects.exists()
    with pytest.raises(PermissionDenied):
        commands.create_organization(user, "Denied", user.pk)


def test_totp_replay_and_backup_consumption(client):
    user = User.objects.create_superuser("admin@example.org", PASSWORD)
    secret, codes = enroll(client, user)
    assert not BackupCode.objects.filter(digest=codes[0]).exists()
    assert client.get("/auth/sessions/").json()["sessions"][0]["verified"]
    post(client, "logout")
    assert login(client, user).json() == {"step": "factor"}
    consumed = Device.objects.get(user=user).last_step
    assert post(client, "verify", code=pyotp.TOTP(secret).at(consumed * 30)).status_code == 403
    assert post(client, "verify", code=codes[0]).status_code == 200
    assert BackupCode.objects.count() == 7
    post(client, "logout")
    login(client, user)
    assert post(client, "verify", code=codes[0]).status_code == 403
    assert not client.get("/auth/session/").json()["authenticated"]


def test_new_totp_period(client, monkeypatch):
    from core.accounts import authentication
    user = User.objects.create_superuser("admin@example.org", PASSWORD)
    secret, _ = enroll(client, user)
    post(client, "logout")
    login(client, user)
    later = now() + timedelta(seconds=60)
    monkeypatch.setattr(authentication, "now", lambda: later)
    assert post(client, "verify", code=pyotp.TOTP(secret).at(later)).status_code == 200
    assert post(client, "verify", code=pyotp.TOTP(secret).at(later)).status_code == 403


def test_expired_pending_and_limiter(client):
    user = User.objects.create_superuser("test@example.org", PASSWORD)
    login(client, user)
    session = client.session
    session["deadline"] = 1
    session.save()
    assert post(client, "setup", token=token()).status_code == 403
    for _ in range(7):
        assert login(client, user, "bad").status_code == 403
    assert login(client, user).status_code == 429


def test_session_ownership_rotation_and_logout():
    first = Client(enforce_csrf_checks=True)
    user = User.objects.create_user("regular@example.org", PASSWORD)
    assert login(first, user).status_code == 403
    csrf = first.get("/auth/session/").json()["csrf"]
    assert login(first, user, csrfmiddlewaretoken=csrf).json()["step"] == "authenticated"
    assert post(first, "logout", csrfmiddlewaretoken=csrf).status_code == 403
    second, stranger = Client(), Client()
    login(second, user)
    login(stranger, User.objects.create_user("other@example.org", PASSWORD))
    rows = first.get("/auth/sessions/").json()["sessions"]
    assert len(rows) == 2 and sum(row["current"] for row in rows) == 1
    assert first.session.session_key not in str(rows)
    remote = next(row["id"] for row in rows if not row["current"])
    assert post(stranger, "revoke", id=remote).status_code == 403
    csrf = first.get("/auth/session/").json()["csrf"]
    assert post(first, "revoke", id=remote, csrfmiddlewaretoken=csrf).status_code == 200
    assert second.get("/auth/sessions/").status_code == 401
    assert post(first, "logout", csrfmiddlewaretoken=csrf).status_code == 200
    assert first.get("/auth/sessions/").status_code == 401


def test_reset_preserves_factor_and_invalidates_sessions(client, django_capture_on_commit_callbacks):
    user = User.objects.create_user("user@example.org", PASSWORD)
    _, codes = enroll(client, user, optional=True)
    pending = Client()
    login(pending, user)
    browser = Client()
    with django_capture_on_commit_callbacks(execute=True):
        known = post(browser, "reset", email=user.email)
        unknown = post(browser, "reset", email="missing@example.org")
    assert known.json() == unknown.json()
    value = token()
    assert post(browser, "reset-confirm", token=value, password="123").status_code == 400
    assert post(browser, "reset-confirm", token=value, password=NEW).status_code == 200
    assert post(browser, "reset-confirm", token=value, password=PASSWORD).status_code == 403
    assert client.get("/auth/sessions/").status_code == 401
    assert post(pending, "verify", code=codes[0]).status_code == 403
    assert login(browser, user).status_code == 403
    assert login(browser, user, NEW).json()["step"] == "factor"


def test_privilege_escalation_and_invitations(client, verified, django_capture_on_commit_callbacks):
    op = User.objects.create_superuser("op@example.org")
    verified(op)
    admin = User.objects.create_user("admin@example.org", PASSWORD)
    assert login(client, admin).json()["step"] == "authenticated"
    org = commands.create_organization(op, "Lab", admin.pk)
    assert client.get("/auth/sessions/").status_code == 401
    with pytest.raises(PermissionDenied):
        commands.create_team(admin, org, "No factor")
    enroll(client, admin)
    email = "invitee@example.org"
    with django_capture_on_commit_callbacks(execute=True):
        assert post(client, "invite", organization=uuid4(), email=email).status_code == 403
        assert post(client, "invite", organization=org, email=email).status_code == 200
    invited = Client()
    value = token()
    assert not Ticket.objects.filter(digest=value).exists()
    assert post(invited, "accept", token=value, password=NEW).status_code == 200
    assert post(invited, "accept", token=value, password=NEW).status_code == 403
    assert Membership.objects.filter(organization_id=org, user__email=email).exists()
    assert Organization.objects.count() == 1
    LoginSession.objects.filter(user=admin).update(verified_at=now() - timedelta(minutes=16))
    assert post(client, "invite", organization=org, email="next@example.org").status_code == 403


def test_expired_ticket_and_existing_account(client, verified, django_capture_on_commit_callbacks):
    owner = User.objects.create_superuser("admin@example.org", PASSWORD)
    verified(owner)
    org = commands.create_organization(owner, "Lab", owner.pk)
    existing = User.objects.create_user("existing@example.org", PASSWORD)
    enroll(client, owner)
    guest = Client()
    with django_capture_on_commit_callbacks(execute=True):
        post(client, "invite", organization=org, email=existing.email)
    value = token()
    assert post(guest, "accept", token=value, password=NEW).status_code == 403
    assert post(client, "accept", token=value).status_code == 403
    login(guest, existing)
    assert post(guest, "accept", token=value).status_code == 200
    with django_capture_on_commit_callbacks(execute=True):
        post(guest, "reset", email=existing.email)
    Ticket.objects.update(expires=now() - timedelta(seconds=1))
    assert post(guest, "reset-confirm", token=token(), password=NEW).status_code == 403


def test_html_flow_with_csrf_and_code_rotation():
    import re
    browser = Client(enforce_csrf_checks=True)
    user = User.objects.create_superuser("html@example.org", PASSWORD)

    def form(route, **fields):
        return post(browser, route, html="1", csrfmiddlewaretoken=browser.cookies["csrftoken"].value,
                    **fields)

    page = browser.get("/auth/")
    assert page.status_code == 200 and "no-store" in page["Cache-Control"]
    assert "frame-ancestors 'none'" in page["Content-Security-Policy"]
    assert "Подтвердите почту" in form("login", email=user.email, password=PASSWORD).content.decode()
    setup = form("setup", token=token())
    secret = re.search(r"<code>([A-Z2-7]+)</code>", setup.content.decode())[1]
    result = form("verify", code=pyotp.TOTP(secret).now())
    assert result.status_code == 200
    assert "Активные сессии" in result.content.decode()
    assert result.content.count(b"<code>") == 8
    assert b"<code>" not in browser.get("/auth/").content
    before = set(BackupCode.objects.values_list("digest", flat=True))
    assert form("codes", password="wrong").status_code == 403
    assert form("codes", password=PASSWORD).status_code == 200
    assert not BackupCode.objects.filter(digest__in=before).exists()


def test_no_password_only_session_for_admin(client):
    user = User.objects.create_superuser("forced@example.org", PASSWORD)
    client.force_login(user)
    assert client.get("/auth/sessions/").status_code == 401
    assert post(client, "invite", organization=uuid4(), email="foo@example.org").status_code == 401


def test_pending_enrollment_bound_to_browser(client):
    user = User.objects.create_superuser("bound@example.org", PASSWORD)
    login(client, user)
    first = token()
    another = Client()
    login(another, user)
    assert post(another, "setup", token=first).status_code == 403
    assert post(client, "setup", token=first).status_code == 200
    assert post(client, "setup", token=first).status_code == 403
