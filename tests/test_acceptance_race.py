"""Two independent DB connections. SQLite shared in-memory tests bypass busy_timeout."""
import os
from pathlib import Path
import subprocess
import sys


def test_parallel_acceptance(tmp_path):
    subprocess.run(
        [sys.executable, str(Path(__file__).resolve())], cwd=tmp_path, check=True, timeout=45,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
             "DJANGO_SETTINGS_MODULE": "config.settings"},
    )


if __name__ == "__main__":
    import django
    from cryptography.fernet import Fernet
    from django.conf import settings
    from tempfile import TemporaryDirectory

    # Refuse to use an existing database even for a manual invocation.
    folder = TemporaryDirectory()
    settings.DATABASES["default"]["NAME"] = Path(folder.name) / "race.sqlite3"
    settings.STORAGE_KEY = Fernet.generate_key()
    django.setup()
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from django.contrib.sessions.backends.db import SessionStore
    from django.core.exceptions import ValidationError
    from django.core.files.uploadedfile import SimpleUploadedFile
    from django.core.management import call_command
    from django.db import connection
    from django.utils.timezone import now
    from core.activations import set_enabled
    from core.audit.services import verify_chain
    from core.events.models import Outbox
    from core.identity.models import LoginSession, User
    from core.jobs.worker import run_batch
    from core.organizations import commands as cmd
    from core.organizations.models import AccessChange
    from modules.tasks import reviews, revisions, services
    from modules.tasks.models import Acceptance

    call_command("migrate", interactive=False, verbosity=0)
    owner = User.objects.create_superuser("admin@example.org")
    lead, worker, reviewer = [User.objects.create_user(f"test{i}@example.org") for i in range(3)]
    for user in (owner, lead, reviewer):
        session = SessionStore()
        session.create()
        user._login_key = session.session_key
        LoginSession.objects.create(user=user, session_id=user._login_key, verified_at=now())
    org = cmd.create_organization(owner, "Бюро", owner.pk)
    set_enabled(owner, org, "tasks", True)
    team = cmd.create_team(owner, org, "Расчёты")
    for user, rules in [(lead, {"teams.manage": True}), (worker, {"files.upload": True}),
                        (reviewer, {"files.read": True})]:
        mid = cmd.add_member(owner, org, user.pk)
        user.mid = mid
        cmd.set_team_member(owner, org, team, mid, present=True)
        role = cmd.create_role(owner, org, user.email, {"teams.read": True, "files.read": True, **rules},
                               team=team)
        cmd.set_role(owner, org, role, mid, assigned=True)
    task = services.create(lead, org, team=team, title="Расчёт", expected_result="Отчёт",
                           assignees=[worker.mid])
    reviews.assign(lead, org, task, reviewer.mid)
    file = revisions.upload(worker, org, task, SimpleUploadedFile("result.txt", b"evidence"))
    run_batch(limit=100, seconds=10)
    rev = revisions.submit(worker, org, task, base_revision=0, result="Отчёт", evidence=file.id)
    check = reviews.check(reviewer, org, task, revision=1, passed=True, explanation="Сверено")
    baseline = verify_chain(org)["count"]
    barrier = Barrier(2)

    def accept():
        try:
            actor = User.objects.get(pk=reviewer.pk)
            actor._login_key = reviewer._login_key
            barrier.wait(timeout=5)
            reviews.accept(actor, org, task, revision=1, review=check.id)
            return "accepted"
        except ValidationError as error:
            return error.code
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(accept) for _ in range(2)]
        assert sorted(f.result(timeout=10) for f in futures) == ["accepted", "stale_revision"]
    decision = Acceptance.objects.get()
    assert decision.review_id == check.id and decision.task_id == task
    assert verify_chain(org)["count"] == baseline + 1
    change = AccessChange.objects.get(action="tasks.accepted")
    assert change.pk == decision.change_id and change.target_id == task and change.related_id == rev.id
    assert Outbox.objects.get(kind="tasks.accepted").pk == change.pk
    connection.close()
    folder.cleanup()
