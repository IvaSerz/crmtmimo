"""Exercise an actual process death and two independent Cron invocations on disk."""
import os
from pathlib import Path
import subprocess
import sys


def test_process_death_then_parallel_recovery(tmp_path):
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
           "DJANGO_SETTINGS_MODULE": "config.settings"}
    startup = """
import os, django
from django.conf import settings
settings.DATABASES['default']['NAME'] = os.path.abspath('queue-test.sqlite3')
django.setup()
from django.core.management import call_command
from core.jobs.models import Job, EventCount, Receipt, State
from core.jobs import worker
from core.events.models import Outbox
"""

    def start(code):
        return subprocess.Popen(
            [sys.executable, "-c", startup + code], cwd=tmp_path, env=env,
        )

    crashed = start("""
from core.events.services import record_change
from core.identity.models import User
from core.organizations.models import Organization
from django.db import transaction
from uuid import uuid4
call_command("migrate", interactive=False, verbosity=0)
actor = User.objects.create_user("process@example.org")
org = Organization.objects.create(name="Test")
record_change(actor, org.pk, "sample.created", uuid4())
assert worker.dispatch_one()
lease = worker.claim()
def crash(**kwargs):
    assert EventCount.objects.get().count == 1
    os._exit(47)
Receipt.objects.create = crash
worker.execute(lease)
""")
    assert crashed.wait(timeout=45) == 47

    inspect = start("""
from django.utils.timezone import now
from datetime import timedelta
assert Job.objects.get().state == State.LEASED
assert not EventCount.objects.exists() and not Receipt.objects.exists()
assert worker.claim() is None
Job.objects.update(lease_until=now() - timedelta(seconds=1))
# Simulate a lost dispatch acknowledgement as well.
Outbox.objects.update(dispatched_at=None)
""")
    assert inspect.wait(timeout=30) == 0
    workers = [start('call_command("run_jobs", "--limit", "3")') for _ in range(2)]
    assert [proc.wait(timeout=30) for proc in workers] == [0, 0]
    check = start("""
job = Job.objects.get()
assert job.state == State.DONE and job.attempts == 2
assert Receipt.objects.get().job_id == job.pk
assert EventCount.objects.get().count == 1
assert Outbox.objects.get().dispatched_at
""")
    assert check.wait(timeout=30) == 0
