"""Operate only on the private staging database configured before django.setup()."""
import hashlib
import json

from django.contrib.sessions.models import Session
from django.db import connection, transaction
from django.db.migrations.loader import MigrationLoader
from django.db.models import F

from core.accounts.authentication import _open
from core.accounts.models import BackupCode, Device, Ticket
from core.audit.services import verify_chain
from core.events.models import Outbox
from core.identity.models import LoginSession
from core.jobs.models import Job, Receipt
from core.organizations.models import Assignment, Membership, Organization, Role, Rule, Team, TeamMember
from core.storage.crypto import decrypt
from core.storage.models import Blob, State
from delegations.models import Grant
from modules.tasks.models import Acceptance, Revision, Task

# SHA-256 of trigger DDL in name order from a freshly migrated 0.15.0 database.
GUARDS = "c739a4a07b2c19de63260740253ec720321f9d8ea57b8340ad1cef443f531b0a"


def structural():
    with connection.cursor() as cur:
        if cur.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity")
        if cur.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Foreign key violation")
        rows = cur.execute("SELECT sql FROM sqlite_master WHERE type='trigger' ORDER BY name")
        if hashlib.sha256("\n".join(row[0] for row in rows).encode()).hexdigest() != GUARDS:
            raise ValueError("Trigger definitions differ from release")
    loader = MigrationLoader(connection)
    loader.check_consistent_history(connection)
    if set(loader.applied_migrations) != set(loader.disk_migrations):
        raise ValueError("Different migration set")


def discard_credentials():
    # Only the disposable copy is writable. VACUUM removes deleted payloads.
    with connection.cursor() as cur:
        cur.execute("PRAGMA secure_delete=ON")
    with transaction.atomic():
        Session.objects.all().delete()
        Ticket.objects.all().delete()
        BackupCode.objects.all().delete()
    with connection.cursor() as cur:
        cur.execute("VACUUM")


def fingerprint(*models):
    digest = hashlib.sha256()
    for model in models:
        digest.update(model._meta.label.encode())
        for row in model.objects.order_by("pk").values_list().iterator():
            digest.update(json.dumps(row, default=str, separators=(",", ":")).encode()+b"\n")
    return digest.hexdigest()


def inspect():
    structural()
    if any(model.objects.exists() for model in (Session, LoginSession, Grant, Ticket, BackupCode)):
        raise ValueError("Live credentials in snapshot")
    for device in Device.objects.select_related("user").iterator():
        _open(device.user, device.ciphertext)
    for blob in Blob.objects.iterator(chunk_size=1):
        if blob.state == State.DAMAGED or blob.organization_id != blob.team.organization_id:
            raise ValueError("Damaged or foreign attachment")
        decrypt(blob)
    if (TeamMember.objects.exclude(member__organization=F("team__organization")).exists()
            or Assignment.objects.exclude(member__organization=F("role__organization")).exists()
            or Role.objects.filter(team__isnull=False).exclude(organization=F("team__organization")).exists()
            or Revision.objects.exclude(evidence__team=F("task__team")).exists()
            or Revision.objects.exclude(sha256=F("evidence__sha256")).exists()
            or Acceptance.objects.exclude(review__revision__task=F("task")).exists()):
        raise ValueError("Invalid tenant or evidence binding")
    heads = {str(pk): verify_chain(pk) for pk in Organization.objects.values_list("pk", flat=True)}
    return {
        "audit": heads,
        "roles_sha256": fingerprint(Organization, Membership, Team, TeamMember, Role, Rule, Assignment),
        "events_sha256": fingerprint(Outbox, Job, Receipt),
        "counts": {model._meta.label: model.objects.count() for model in (
            Organization, Membership, Team, Role, Rule, Assignment, Blob, Outbox, Job, Receipt,
            Task, Revision, Acceptance, Device,
        )},
    }
