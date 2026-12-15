"""End-to-end disaster drill. All writes are confined to disposable directories."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import time

from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[1]
DATA = "Исходные данные".encode()
PASSWORD = "local-drill-only-8291"


def seed():
    from django.contrib.sessions.backends.db import SessionStore
    from django.core.files.uploadedfile import SimpleUploadedFile
    from django.core.management import call_command
    from django.test import Client
    from django.utils.timezone import now
    from core.accounts.authentication import _seal
    from core.accounts.models import BackupCode, Device, Ticket
    from core.activations import set_enabled
    from core.audit.services import verify_chain
    from core.identity.models import LoginSession, User
    from core.jobs.worker import run_batch
    from core.organizations import commands as cmd
    from core.storage.services import upload
    from delegations.services import issue
    from modules.tasks import services, revisions, reviews
    from recovery.checks import fingerprint
    from core.organizations.models import Assignment, Membership, Role, Rule, TeamMember
    from core.events.models import Outbox
    from core.jobs.models import Job, Receipt
    import pyotp

    call_command("migrate", interactive=False, verbosity=0)
    owner = User.objects.create_superuser("admin@example.org")
    lead, worker, reviewer = [User.objects.create_user(name+"@example.org", PASSWORD)
                              for name in ("lead", "worker", "reviewer")]
    for actor in (owner, lead, reviewer):
        session = SessionStore()
        session.create()
        actor._login_key = session.session_key
        LoginSession.objects.create(user=actor, session_id=actor._login_key, verified_at=now())
    Device.objects.create(user=owner, ciphertext=_seal(owner, pyotp.random_base32()), last_step=0)
    BackupCode.objects.create(user=owner, digest="a"*64)
    Ticket.objects.create(user=owner, email=owner.email, digest="b"*64, expires=now()+timedelta(minutes=10))
    org = cmd.create_organization(owner, "Бюро", owner.pk)
    other = cmd.create_organization(owner, "Закрытая", owner.pk)
    team = cmd.create_team(owner, org, "Команда")
    foreign = cmd.create_team(owner, other, "Другая команда")
    set_enabled(owner, org, "tasks", True)
    for user, rules in [(lead, {"teams.manage": True}), (worker, {"files.upload": True}),
                        (reviewer, {})]:
        user.mid = cmd.add_member(owner, org, user.pk)
        cmd.set_team_member(owner, org, team, user.mid, present=True)
        role = cmd.create_role(owner, org, user.email, {"teams.read": True, "files.read": True, **rules},
                               team=team)
        cmd.set_role(owner, org, role, user.mid, assigned=True)
    pk = services.create(lead, org, team=team, title="Проверка расчёта",
                         expected_result="Таблица", assignees=[worker.mid])
    reviews.assign(lead, org, pk, reviewer.mid)
    file = upload(worker, org, team, SimpleUploadedFile("result.txt", DATA))
    hidden = upload(owner, other, foreign, SimpleUploadedFile("hidden.txt", b"private"))
    run_batch(limit=100, seconds=10)
    revisions.submit(worker, org, pk, base_revision=0, result="Отчёт", evidence=file.id)
    check = reviews.check(reviewer, org, pk, revision=1, passed=True, explanation="Сверено")
    reviews.accept(reviewer, org, pk, revision=1, review=check.id)
    client = Client()
    client.force_login(worker)
    worker._login_key = client.session.session_key
    LoginSession.objects.create(user=worker, session_id=worker._login_key)
    issue(worker, org, scopes=["tasks.list"], task_ids=[pk])
    assert Outbox.objects.filter(dispatched_at=None).exists() and Receipt.objects.exists()
    return dict(org=org, other=other, team=team, foreign=foreign, task=pk, file=file.id, hidden=hidden.id,
                heads=[verify_chain(org), verify_chain(other)],
                roles=fingerprint(Assignment, Membership, Role, Rule, TeamMember),
                queue=fingerprint(Outbox, Job, Receipt))


def probe(f):
    from django.contrib.sessions.models import Session
    from django.test import Client
    from django.utils.timezone import now
    from core.accounts.models import Device, Ticket, BackupCode
    from core.audit.services import verify_chain
    from core.events.models import Outbox
    from core.identity.models import LoginSession
    from core.jobs.models import Job, Receipt, EventCount
    from core.jobs.worker import run_batch
    from core.organizations.models import Assignment, Membership, Role, Rule, TeamMember
    from delegations.models import Grant
    from recovery.checks import fingerprint
    from uuid import UUID

    assert not any(m.objects.exists() for m in (Session, LoginSession, Ticket, BackupCode, Grant))
    assert Device.objects.count() == 1
    assert [verify_chain(UUID(f[k])) for k in ("org", "other")] == f["heads"]
    assert fingerprint(Assignment, Membership, Role, Rule, TeamMember) == f["roles"]
    assert fingerprint(Outbox, Job, Receipt) == f["queue"]
    client = Client(HTTP_HOST="127.0.0.1")
    assert client.get("/health/").status_code == 200
    assert client.post("/api/v1/session/login/", {"email": "worker@example.org", "password": PASSWORD},
                       content_type="application/json").json()["step"] == "authenticated"
    base = "/api/v1/organizations/"+f["org"]+"/"
    assert client.get(base+"tasks/"+f["task"]+"/").json()["accepted"] is True
    assert client.get(base.replace(f["org"], f["other"])+"tasks/").status_code == 404
    assert client.get(base+"roles/").status_code == 404
    period = {"start": (now()-timedelta(days=1)).isoformat(), "end": now().isoformat()}
    assert client.get(base+"metrics/accepted_count/", period).json()["value"] == 1
    link = "/files/{org}/{team}/{file}/".format(**f)
    result = client.get(link)
    assert result.status_code == 200 and result.content == DATA
    assert client.get("/files/{other}/{foreign}/{hidden}/".format(**f)).status_code == 404
    for _ in range(2):
        run_batch(limit=100, seconds=10)
    assert EventCount.objects.get(organization_id=f["org"], kind="tasks.accepted").count == 1
    assert client.get(base+"metrics/accepted_count/", period).json()["value"] == 1


def test_recovery_drill(tmp_path):
    env = {**os.environ, "PYTHONPATH": str(ROOT), "DJANGO_SETTINGS_MODULE": "config.settings",
           "DJANGO_SECRET_KEY": secrets.token_urlsafe(64), "HTTPS_ONLY": "0",
           **{k: Fernet.generate_key().decode() for k in ("BACKUP_KEY", "STORAGE_KEY", "TOTP_KEY")}}
    source = tmp_path/"source.sqlite3"
    archive = tmp_path/"snapshot.kairo"
    clean = tmp_path/"clean"
    clean.mkdir()
    target = clean/"restored.sqlite3"

    def run(*args, cwd=tmp_path, fail=False, override=None):
        proc = subprocess.run([sys.executable, *args], cwd=cwd, env={**env, **(override or {})},
                              capture_output=True, text=True, timeout=60)
        if fail:
            assert proc.returncode != 0 and not proc.stdout
        else:
            assert proc.returncode == 0, proc.stderr[-1500:]
            return json.loads(proc.stdout)

    fixture = run(__file__, "seed", source)
    backup = run("-m", "recovery", "backup", archive, "--source", source)
    digest = backup["archive_sha256"]
    assert digest == sha256(archive.read_bytes()).hexdigest()
    assert b"SQLite format" not in archive.read_bytes() and DATA not in archive.read_bytes()
    with sqlite3.connect(source) as db:
        assert db.execute("SELECT COUNT(*) FROM delegations_grant").fetchone()[0] == 1
        db.execute("INSERT INTO accounts_ratebucket (key,count,expires) VALUES ('post-snapshot',1,?)",
                   (datetime.now(timezone.utc).isoformat(),))
    db.close()
    incident = datetime.now(timezone.utc)
    started = time.monotonic()
    restore = run("-m", "recovery", "restore", archive, "--sha256", digest, "--target", target, cwd=clean)
    assert restore["counts"] == backup["counts"]
    assert sha256(target.read_bytes()).hexdigest() == backup["database_sha256"]
    with sqlite3.connect(target) as db:
        assert not db.execute("SELECT 1 FROM accounts_ratebucket WHERE key='post-snapshot'").fetchone()
    db.close()
    run(__file__, "probe", target, json.dumps(fixture), cwd=clean)
    print(json.dumps({"snapshot_age_s": (incident-datetime.fromisoformat(backup["snapshot_utc"])).total_seconds(),
                      "lost_control_writes": 1, "restore_and_probe_s": round(time.monotonic()-started, 3),
                      "backup_s": backup["seconds"], "restore_s": restore["seconds"],
                      "bytes": archive.stat().st_size, "counts": backup["counts"]}))
    run("-m", "recovery", "verify", archive, "--sha256", digest)
    # Every failure must leave the published destination untouched.
    before = sha256(target.read_bytes()).digest()
    run("-m", "recovery", "restore", archive, "--target", target, fail=True)
    assert sha256(target.read_bytes()).digest() == before
    run("-m", "recovery", "backup", archive, "--source", source, fail=True)
    rejected = clean/"rejected.sqlite3"
    for key in ("BACKUP_KEY", "STORAGE_KEY", "TOTP_KEY"):
        run("-m", "recovery", "restore", archive, "--target", rejected, fail=True,
            override={key: Fernet.generate_key().decode()})
        assert not rejected.exists()
    run("-m", "recovery", "restore", archive, "--target", rejected, "--sha256", "0"*64, fail=True)
    assert not rejected.exists()
    tampered = bytearray(archive.read_bytes())
    tampered[len(tampered)//2] ^= 1
    broken = tmp_path/"broken.kairo"
    for payload in (tampered, tampered[:32]):
        broken.write_bytes(payload)
        run("-m", "recovery", "restore", broken, "--target", rejected, fail=True)
        assert not rejected.exists()
    scheduled = run("-m", "recovery", "backup", "--directory", tmp_path/"daily", "--source", source)
    assert (tmp_path/"daily"/scheduled["archive"]).is_file()
    with sqlite3.connect(source) as db:
        db.execute("UPDATE storage_blob SET ciphertext=x'00'")
    db.close()
    invalid = tmp_path/"invalid.kairo"
    run("-m", "recovery", "backup", invalid, "--source", source, fail=True)
    assert not invalid.exists()
    with sqlite3.connect(target) as db:
        db.execute("DROP TRIGGER immutable_envelope")
    db.close()
    run("-m", "recovery", "backup", invalid, "--source", target, fail=True)
    assert not invalid.exists()


if __name__ == "__main__":
    import django
    from django.conf import settings
    from django.db import connections

    command, database, *extra = sys.argv[1:]
    path = Path(database).resolve()
    assert path.parent == Path.cwd() and command in ("seed", "probe")
    assert path.exists() == (command == "probe")
    settings.DATABASES["default"]["NAME"] = path
    django.setup()
    try:
        print(json.dumps(seed() if command == "seed" else probe(json.loads(extra[0])), default=str))
    finally:
        connections.close_all()
