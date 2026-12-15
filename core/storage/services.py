from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Sum

from core.events.services import record_change
from core.organizations.models import AccessChange
from core.paging import name_contains
from core.permissions.policy import require
from .crypto import Damaged, decrypt, encrypt
from .inspection import acceptable, clean_name
from .models import Blob, State


@dataclass(frozen=True)
class FileInfo:
    id: UUID
    name: str
    size: int
    sha256: str
    state: str


def _info(blob):
    return FileInfo(blob.pk, blob.name, blob.size, blob.sha256, blob.state)


def upload(actor, org: UUID, team: UUID, uploaded) -> FileInfo:
    require(actor, org, "files.upload", team, lock=False)
    name = clean_name(uploaded.name)
    content = uploaded.read(settings.STORAGE_MAX_BYTES + 1)
    if not content or len(content) > settings.STORAGE_MAX_BYTES:
        raise ValidationError("Invalid file size")
    with transaction.atomic():
        require(actor, org, "files.upload", team)
        used = Blob.objects.filter(organization_id=org).aggregate(n=Sum("size", default=0))["n"]
        if used + len(content) > settings.STORAGE_ORG_BYTES:
            raise ValidationError("Organization quota reached")
        blob = Blob(organization_id=org, team_id=team, uploader_id=actor.pk, name=name,
                    size=len(content), sha256=sha256(content).hexdigest())
        blob.ciphertext = encrypt(blob, content)
        blob.save(force_insert=True)
        record_change(actor, org, "file.uploaded", blob.pk, team)
        return _info(blob)


def pending_blob(event):
    ctx = event.context
    change = AccessChange.objects.filter(
        pk=event.subject.object_id, organization_id=ctx.organization, action="file.uploaded",
        actor_id=ctx.actor, seal__correlation=ctx.correlation,
    ).first()
    if not change:
        raise PermissionDenied
    return Blob.objects.filter(
        organization_id=ctx.organization, team_id=change.related_id,
        pk=change.target_id, uploader_id=ctx.actor,
    ).first()


@transaction.atomic
def inspect_pending(event):
    blob = pending_blob(event)
    if not blob:
        raise PermissionDenied
    if blob.state != State.QUARANTINE:
        return
    require(blob.uploader, blob.organization_id, "files.upload", blob.team_id)
    try:
        data = decrypt(blob)
        state = State.READY if acceptable(blob.name, data) else State.REJECTED
    except Damaged:
        state = State.DAMAGED
    record_change(blob.uploader, blob.organization_id, f"file.{state}", blob.pk, blob.team_id,
                  correlation=event.context.correlation)
    blob.state = state
    blob.save(update_fields=["state"])


def listing(actor, org: UUID, team: UUID, *, offset=0, limit=50, q="", window=None):
    require(actor, org, "files.read", team, lock=False)
    if not 0 <= offset <= 2**31 or not 1 <= limit <= 100:
        raise ValidationError("Invalid page")
    rows = Blob.objects.filter(
        organization_id=org, team_id=team, state=State.READY,
    ).defer("ciphertext").order_by("-created_at", "pk")
    if q:
        rows = name_contains(rows, q)
    return tuple(_info(blob) for blob in (window.select(rows) if window else rows[offset:offset+limit]))


def download(actor, org: UUID, team: UUID, file_id: UUID):
    with transaction.atomic():
        require(actor, org, "files.read", team)
        blob = Blob.objects.filter(pk=file_id, organization_id=org, team_id=team,
                                   state=State.READY).first()
        if not blob:
            raise PermissionDenied
        try:
            content = decrypt(blob)
        except Damaged:
            blob.state = State.DAMAGED
            blob.save(update_fields=["state"])
            record_change(actor, org, "file.damaged", blob.pk, team)
        else:
            record_change(actor, org, "file.downloaded", blob.pk, team)
            return _info(blob), content
    # Commit the integrity incident before denying the response.
    raise PermissionDenied
