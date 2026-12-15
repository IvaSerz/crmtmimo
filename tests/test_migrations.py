import os
import subprocess
import sys
from pathlib import Path


def test_fresh_database_and_reversible_schema(tmp_path):
    # The child process has no access to the configured database via its alias.
    script = """
import django
from django.conf import settings
settings.DATABASES['default']['NAME'] = 'scratch.sqlite3'
django.setup()
from django.core.management import call_command
from django.db import connection
call_command('migrate', 'organizations', '0003', interactive=False)
from core.organizations.models import Organization, Role, Rule, Assignment, Membership
from core.identity.models import User
actor = User.objects.create_user("test@example.org")
org = Organization.objects.create(name="Legacy")
role = Role.objects.create(organization=org, system=True, name="Admin")
custom = Role.objects.create(organization=org, name="Other")
member = Membership.objects.create(organization=org, user=actor)
Assignment.objects.create(member=member, role=role)
from core.organizations.models import AccessChange
old = AccessChange.objects.create(organization=org, actor=actor, action="team.created",
                                  target_id=org.pk)
call_command('migrate', interactive=False)
from core.audit.services import verify_chain
from core.audit.models import Seal
assert Seal.objects.get(change_id=old.pk).legacy
assert verify_chain(org.pk)["count"] == 1
for action in ("audit.read", "files.read", "files.upload"):
    assert Rule.objects.get(role=role, action=action).allow
assert Rule.objects.get(role=role, action="modules.manage").allow
assert not Rule.objects.filter(role=custom).exists()

# Separate connections on a file-backed SQLite DB exercise BEGIN IMMEDIATE.
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from core.activations import set_enabled, history
from django.contrib.sessions.backends.db import SessionStore
from django.utils.timezone import now
from core.identity.models import LoginSession
session = SessionStore()
session.create()
actor._login_key = session.session_key
LoginSession.objects.create(user=actor, session_id=actor._login_key, verified_at=now())
barrier = Barrier(2)
def activate():
    try:
        barrier.wait(timeout=5)
        return set_enabled(actor, org.pk, "directory", True)
    finally:
        connection.close()

with ThreadPoolExecutor(max_workers=2) as pool:
    futures = [pool.submit(activate) for _ in range(2)]
    assert sorted(f.result(timeout=10) for f in futures) == [False, True]
assert len(history(actor, org.pk)) == 1
from django.core.exceptions import ValidationError
from core.objects.services import register, connect
from core.objects.models import Edge, Kind
from core.organizations.commands import create_team
for action in ("teams.read", "teams.create", "teams.manage"):
    Rule.objects.create(role=role, action=action, allow=True)
teams = [create_team(actor, org.pk, name) for name in ("One", "Two")]
nodes = [register(actor, org.pk, "core.team", team, team).ref.object_id for team in teams]
barrier = Barrier(2)
def add_edge(source, target):
    try:
        barrier.wait(timeout=5)
        connect(actor, org.pk, source, target, Kind.DEPENDS_ON)
        return "added"
    except ValidationError as error:
        return error.code
    finally:
        connection.close()

with ThreadPoolExecutor(max_workers=2) as pool:
    futures = [pool.submit(add_edge, *pair) for pair in (nodes, nodes[::-1])]
    assert sorted(f.result(timeout=10) for f in futures) == ["added", "cycle"]
assert Edge.objects.count() == 1
assert verify_chain(org.pk)["count"] == 7
call_command('migrate', 'organizations', '0003', interactive=False)
assert not Rule.objects.filter(action="modules.manage").exists()
assert "directory_teamprofile" not in connection.introspection.table_names()
assert "tasks_task" not in connection.introspection.table_names()
assert "delegations_grant" not in connection.introspection.table_names()
call_command('migrate', 'identity', 'zero', interactive=False)
assert 'identity_user' not in connection.introspection.table_names()
assert 'organizations_team' not in connection.introspection.table_names()
call_command('migrate', interactive=False)
assert 'organizations_team' in connection.introspection.table_names()
assert 'tasks_assignee' in connection.introspection.table_names()
assert 'delegations_grant' in connection.introspection.table_names()
"""
    subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
             "DJANGO_SETTINGS_MODULE": "config.settings"},
        check=True, timeout=45,
    )
