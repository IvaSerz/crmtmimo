import hashlib
import json
from datetime import timedelta
from io import BytesIO, StringIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.test import Client
from django.utils.timezone import now
from PIL import Image

from core.activations import set_enabled
from core.audit.models import Seal
from core.audit.services import correlation_scope, history, verify_chain
from core.events.models import Outbox
from core.identity.models import LoginSession, User
from core.jobs.models import Job, State as JobState
from core.jobs.worker import run_batch
from core.organizations import commands as cmd
from core.organizations.models import AccessChange, ModuleTransition
from core.storage import services as store
from core.storage.crypto import KeyUnavailable
from core.storage.models import Blob, State

pytestmark = pytest.mark.django_db
DATA = "Исходные измерения".encode()


@pytest.fixture
def env(settings, verified):
    settings.STORAGE_KEY = Fernet.generate_key()
    owner = User.objects.create_superuser("operator@example.org")
    member = User.objects.create_user("member@example.org")
    verified(owner)
    x, y = [cmd.create_organization(owner, name, owner.pk) for name in ("X", "Y")]
    a, b = [cmd.create_team(owner, x, name) for name in ("A", "B")]
    c = cmd.create_team(owner, y, "C")
    mid = cmd.add_member(owner, x, member.pk)
    cmd.set_team_member(owner, x, a, mid, present=True)
    return SimpleNamespace(owner=owner, member=member, x=x, y=y, a=a, b=b, c=c, mid=mid)


def grant(e, rules, team=None):
    role = cmd.create_role(e.owner, e.x, str(uuid4()), rules, team=team)
    cmd.set_role(e.owner, e.x, role, e.mid, assigned=True)
    return role


def put(e, name="замеры.txt", data=DATA):
    return store.upload(e.owner, e.x, e.a, SimpleUploadedFile(name, data))


def process():
    return run_batch(limit=100, seconds=10)


def session(user):
    client = Client(enforce_csrf_checks=True)
    client.force_login(user)
    LoginSession.objects.create(user=user, session_id=client.session.session_key, verified_at=now())
    return client


def test_chain_scope_correlation_and_cli(env):
    e = env
    with correlation_scope() as trace:
        set_enabled(e.owner, e.x, "directory", True)
        grant(e, {"files.read": True}, team=e.a)
    rows = history(e.owner, e.x, correlation=trace)
    assert [r["action"] for r in rows] == ["role.granted", "role.created", "module.enabled"]
    assert rows[0]["previous"] == rows[1]["digest"]
    assert rows[1] == history(e.owner, e.x, before=rows[0]["position"], limit=1)[0]
    assert history(e.owner, e.y, correlation=trace) == ()
    assert Outbox.objects.filter(correlation=trace).count() == 3
    with pytest.raises(PermissionDenied):
        history(e.member, e.x)
    result = StringIO()
    call_command("verify_audit", "--organization", str(e.x), stdout=result)
    assert json.loads(result.getvalue()) == {"count": rows[0]["position"], "head": rows[0]["digest"]}
    assert verify_chain(e.y)["count"] == 2
    checkpoint = (rows[0]["position"], rows[0]["digest"])
    cmd.create_team(e.owner, e.x, "Later")
    assert verify_chain(e.x, checkpoint=checkpoint)["count"] == checkpoint[0] + 1
    with pytest.raises(ValidationError, match="checkpoint"):
        verify_chain(e.x, checkpoint=(checkpoint[0], "0" * 64))


def test_db_blocks_updates_deletes_and_replace(env):
    e = env
    set_enabled(e.owner, e.x, "directory", True)
    for operation in (
        lambda: AccessChange.objects.update(action="modified"),
        lambda: Seal.objects.update(digest="0" * 64),
        lambda: ModuleTransition.objects.update(enabled=False),
        lambda: ModuleTransition.objects.all().delete(),
        lambda: Seal.objects.all().delete(),
        lambda: connection.cursor().execute("DELETE FROM organizations_accesschange"),
        lambda: connection.cursor().execute(
            "INSERT OR REPLACE INTO organizations_accesschange SELECT * FROM organizations_accesschange"
            if connection.vendor == "sqlite" else
            "INSERT INTO organizations_accesschange SELECT * FROM organizations_accesschange "
            "ON CONFLICT (id) DO UPDATE SET action = EXCLUDED.action"
        ),
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            operation()
    assert verify_chain(e.x)["count"] == 6


def test_detect_incomplete_or_corrupt_history(env):
    e = env
    change = AccessChange.objects.create(organization_id=e.x, actor=e.owner,
                                         action="untracked", target_id=e.a)
    with pytest.raises(ValidationError, match="Unsealed"):
        verify_chain(e.x)
    last = history(e.owner, e.x)[0]
    Seal.objects.create(organization_id=e.x, change=change, correlation=uuid4(),
                        digest="0" * 64, previous=last["digest"], position=last["position"] + 1)
    with pytest.raises(ValidationError, match="mismatch"):
        verify_chain(e.x)
    assert verify_chain(e.y)["count"] == 2


def test_upload_quarantine_scan_and_download(env):
    e = env
    info = put(e)
    assert info.state == State.QUARANTINE
    assert info.sha256 == hashlib.sha256(DATA).hexdigest()
    assert DATA not in bytes(Blob.objects.get().ciphertext)
    assert not store.listing(e.owner, e.x, e.a)
    with pytest.raises(PermissionDenied):
        store.download(e.owner, e.x, e.a, info.id)
    assert process()["dead"] == 0
    ready, data = store.download(e.owner, e.x, e.a, info.id)
    assert data == DATA and ready.state == State.READY
    records = [r for r in history(e.owner, e.x) if r["target"] == info.id]
    assert [r["action"] for r in records] == ["file.downloaded", "file.ready", "file.uploaded"]
    assert records[1]["correlation"] == records[2]["correlation"]
    assert info.name not in str(records) and DATA.decode() not in str(records)
    assert verify_chain(e.x)["head"] == records[0]["digest"]


@pytest.mark.parametrize("damage", ["truncated", "modified", "swapped"])
def test_damage_denies_download_and_records_incident(env, damage):
    e = env
    item = put(e)
    other = store.upload(e.owner, e.y, e.c, SimpleUploadedFile("замеры.txt", DATA))
    process()
    encrypted = bytes(Blob.objects.get(pk=item.id).ciphertext)
    changed = {
        "truncated": encrypted[:-1],
        "modified": encrypted[:-1] + bytes([encrypted[-1] ^ 1]),
        "swapped": Blob.objects.get(pk=other.id).ciphertext,
    }[damage]
    Blob.objects.filter(pk=item.id).update(ciphertext=changed)
    with pytest.raises(PermissionDenied):
        store.download(e.owner, e.x, e.a, item.id)
    assert Blob.objects.get(pk=item.id).state == State.DAMAGED
    assert not store.listing(e.owner, e.x, e.a)
    assert history(e.owner, e.x)[0]["action"] == "file.damaged"
    assert store.download(e.owner, e.y, e.c, other.id)[1] == DATA


def test_scope_explicit_denial_and_revocation(env):
    e = env
    item = put(e)
    second = store.upload(e.owner, e.x, e.b, SimpleUploadedFile("other.txt", DATA))
    process()
    grant(e, {"teams.read": True})
    with pytest.raises(PermissionDenied):
        store.download(e.member, e.x, e.a, item.id)
    reader = grant(e, {"files.read": True}, e.a)
    assert store.download(e.member, e.x, e.a, item.id)[1] == DATA
    for actor, org, team, pk in (
        (e.member, e.x, e.b, second.id), (e.member, e.x, e.a, second.id),
        (e.owner, e.y, e.c, item.id), (e.owner, e.y, e.a, item.id),
        (e.member, e.y, e.c, item.id),
    ):
        with pytest.raises(PermissionDenied):
            store.download(actor, org, team, pk)
    with pytest.raises(PermissionDenied):
        store.upload(e.member, e.x, e.a, SimpleUploadedFile("x.txt", DATA))
    deny = grant(e, {"files.read": False})
    with pytest.raises(PermissionDenied):
        store.download(e.member, e.x, e.a, item.id)
    cmd.set_role(e.owner, e.x, deny, e.mid, assigned=False)
    cmd.set_role(e.owner, e.x, reader, e.mid, assigned=False)
    with pytest.raises(PermissionDenied):
        store.download(e.member, e.x, e.a, item.id)


def test_lost_upload_authority_before_worker(env):
    e = env
    role = grant(e, {"files.upload": True}, e.a)
    item = store.upload(e.member, e.x, e.a, SimpleUploadedFile("x.txt", DATA))
    cmd.set_role(e.owner, e.x, role, e.mid, assigned=False)
    process()
    assert Blob.objects.get(pk=item.id).state == State.QUARANTINE
    assert Job.objects.get(consumer="core.inspect_file").state == JobState.DEAD


def test_limits_formats_and_real_image(env, settings):
    e = env
    settings.STORAGE_MAX_BYTES = 100
    for name, data in [("bad.exe", b"test"), ("empty.txt", b""), ("a.txt", b"x"*101),
                       ("macro.docm", b"PK"), ("x.zip", b"PK")]:
        with pytest.raises(ValidationError):
            put(e, name, data)
    assert Blob.objects.count() == 0
    image = BytesIO()
    Image.new("RGB", (2, 2)).save(image, "PNG")
    good = put(e, "image.png", image.getvalue())
    for name, data in (("rename.png", DATA), ("a.txt", b"<script>"), ("a.md", b"PK\x03\x04"),
                       ("a.json", b"{"), ("a.txt", b"\x00")):
        put(e, name, data)
    process()
    assert Blob.objects.filter(state=State.REJECTED).count() == 5
    assert store.download(e.owner, e.x, e.a, good.id)[1] == image.getvalue()
    settings.STORAGE_ORG_BYTES = 1
    with pytest.raises(ValidationError):
        put(e)


def test_metadata_and_tenant_constraints(env):
    e = env
    put(e)
    for change in ({"team_id": e.b}, {"organization_id": e.y}, {"sha256": "0"*64},
                   {"state": State.READY}):
        with pytest.raises(IntegrityError), transaction.atomic():
            Blob.objects.update(**change)
    original = Blob.objects.get()
    original.pk = uuid4()
    original.team_id = e.c
    with pytest.raises(IntegrityError), transaction.atomic():
        original.save(force_insert=True)


def test_key_unavailable_and_atomic_rollback(env, settings, monkeypatch):
    e = env
    with monkeypatch.context() as patch:
        def fail(*args, **kwargs):
            raise IntegrityError
        patch.setattr("core.events.services.publish", fail)
        with pytest.raises(IntegrityError):
            put(e)
    assert not Blob.objects.exists()
    assert verify_chain(e.x)["count"] == 5
    item = put(e)
    process()
    original = settings.STORAGE_KEY
    settings.STORAGE_KEY = Fernet.generate_key()
    with pytest.raises(KeyUnavailable):
        store.download(e.owner, e.x, e.a, item.id)
    settings.STORAGE_KEY = original
    assert store.download(e.owner, e.x, e.a, item.id)[1] == DATA


def test_http_csrf_private_download_and_audit(env):
    e = env
    client = session(e.owner)
    url = f"/files/{e.x}/{e.a}/"
    assert client.post(url, {"file": SimpleUploadedFile("x.txt", DATA)}).status_code == 403
    csrf = client.get("/auth/session/").json()["csrf"]
    response = client.post(url, {"file": SimpleUploadedFile("x.txt", DATA)}, HTTP_X_CSRFTOKEN=csrf)
    assert response.status_code == 202
    path = url + response.json()["id"] + "/"
    assert client.get(path).status_code == 404
    process()
    result = client.get(path)
    assert result.content == DATA
    assert "no-store" in result["Cache-Control"]
    assert result["Content-Disposition"].startswith("attachment")
    assert result["X-Content-Type-Options"] == "nosniff"
    assert result["Content-Type"] == "application/octet-stream"
    outsider = session(e.member)
    assert outsider.get(path).status_code == outsider.get(url + str(uuid4()) + "/").status_code == 404
    assert Client().get(path).status_code == 404
    assert client.get(f"/media/{response.json()['id']}").status_code == 404
    assert client.get(f"/audit/{e.x}/").status_code == 200
    assert outsider.get(f"/audit/{e.x}/").status_code == 404
    LoginSession.objects.filter(user=e.owner).update(verified_at=now()-timedelta(minutes=16))
    assert client.get(f"/audit/{e.x}/").status_code == 404
