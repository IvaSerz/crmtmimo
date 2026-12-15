"""Isolated browser fixtures. Never migrate or populate a developer database."""
import os
import secrets
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import django
import pyotp
from cryptography.fernet import Fernet
from django.conf import settings
from django.core.management import call_command


def seed():
    from django.contrib.sessions.backends.db import SessionStore
    from django.utils.timezone import now
    from core.identity.models import LoginSession, User
    from core.accounts.models import Device, BackupCode
    from core.accounts.authentication import _seal
    from core.accounts.security import digest
    from core.organizations import commands as cmd
    from core.activations import set_enabled
    from core.objects.services import register
    from modules.directory.services import describe

    owner = User.objects.create_superuser("admin@example.org", "Browser-only-123!")
    Device.objects.create(user=owner, ciphertext=_seal(owner, pyotp.random_base32()), last_step=0)
    BackupCode.objects.create(user=owner, digest=digest("b" * 32))
    session = SessionStore()
    session.create()
    owner._login_key = session.session_key
    LoginSession.objects.create(user=owner, session_id=owner._login_key, verified_at=now())
    reader = User.objects.create_user("reader@example.org", "Browser-only-123!")
    org = cmd.create_organization(owner, "КБ «Орбита»", owner.pk)
    other = cmd.create_organization(owner, "Центр оптики", owner.pk)
    cmd.add_member(owner, other, reader.pk)
    cmd.create_team(owner, other, "Фотоника")
    staff = {}
    for name in ("irina", "pavel", "alex", "oleg", "maria", "ivan", "anna"):
        user = User.objects.create_user(name+"@example.org", "Browser-only-123!")
        staff[name] = cmd.add_member(owner, org, user.pk)
        if name in ("irina", "oleg"):
            Device.objects.create(user=user, ciphertext=_seal(user, pyotp.random_base32()), last_step=0)
            BackupCode.objects.create(user=user, digest=digest(("c" if name == "irina" else "d") * 32))
    for name in ("Аэродинамика", "Конструкторское бюро", "Материаловедение",
                 "Программные системы", "Системный анализ"):
        team = cmd.create_team(owner, org, name)
        register(owner, org, "core.team", team, team)
    mid = cmd.add_member(owner, org, reader.pk)
    role = cmd.create_role(owner, org, "Наблюдатель", {"teams.read": True, "files.read": True}, team=team)
    cmd.set_team_member(owner, org, team, mid, present=True)
    cmd.set_role(owner, org, role, mid, assigned=True)
    set_enabled(owner, org, "directory", True)
    describe(owner, org, team, "Анализ систем")
    leader = cmd.create_role(owner, org, "Руководитель",
                             {"teams.read": True, "teams.manage": True}, team=team)
    for name in ("irina", "pavel", "alex", "oleg"):
        cmd.set_team_member(owner, org, team, staff[name], present=True)
        cmd.set_role(owner, org, leader if name == "irina" else role, staff[name], assigned=True)
    set_enabled(owner, org, "tasks", True)
    from django.core.files.uploadedfile import SimpleUploadedFile
    from core.jobs.worker import run_batch
    from core.storage.services import upload
    upload_role = cmd.create_role(owner, org, "Загрузка", {"files.upload": True}, team=team)
    cmd.set_role(owner, org, upload_role, staff["alex"], assigned=True)
    upload(User.objects.get(email="alex@example.org"), org, team,
           SimpleUploadedFile("result.txt", b"sample result"))
    run_batch(limit=100, seconds=10)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    os.environ.update(DJANGO_SETTINGS_MODULE="config.settings", DJANGO_SECRET_KEY=secrets.token_urlsafe(),
                      TOTP_KEY=Fernet.generate_key().decode(), HTTPS_ONLY="0")
    with TemporaryDirectory() as tmp:
        settings.DATABASES["default"]["NAME"] = Path(tmp) / "browser.sqlite3"
        settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
        settings.STORAGE_KEY = Fernet.generate_key()
        django.setup()
        call_command("migrate", interactive=False, verbosity=0)
        seed()
        call_command("runserver", "127.0.0.1:8764", use_reloader=False, verbosity=0)
