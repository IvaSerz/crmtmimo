"""One append-only stream per task, shared by its current assignees."""
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from core.activations import require_module
from core.events.services import record_change
from core.permissions.policy import allowed, principal, require
from core.storage import services as storage
from core.storage.crypto import Damaged, decrypt
from core.storage.models import Blob, State
from .manifest import TASKS
from .models import Assignee, Revision
from .services import detail


@dataclass(frozen=True)
class RevisionInfo:
    id: UUID
    number: int
    author: UUID
    result: str
    created_at: datetime
    evidence: UUID | None
    sha256: str | None


def _info(row, readable):
    return RevisionInfo(row.pk, row.number, row.assignment.member_id, row.result,
                        row.created_at, row.evidence_id if readable else None,
                        row.sha256 if readable else None)


def history(actor, org, task, *, window=None):
    item = detail(actor, org, task)
    readable = allowed(actor, org, "files.read", item.team)
    rows = Revision.objects.filter(task_id=task).select_related("assignment").order_by("-number")
    return tuple(_info(r, readable) for r in (window.select(rows) if window else rows))


def _assignment(actor, org, item):
    member = principal(actor, org)
    return Assignee.objects.filter(task_id=item.id, member=member, seat__member=member,
                                   seat__team_id=item.team).first()


def _ready(actor, org, team):
    return Blob.objects.filter(organization_id=org, team_id=team, uploader=actor, state=State.READY)


def options(actor, org, task):
    item = detail(actor, org, task)
    if item.accepted or not _assignment(actor, org, item) or not allowed(actor, org, "files.read", item.team):
        return None
    return {
        "upload": allowed(actor, org, "files.upload", item.team),
        "files": tuple(_ready(actor, org, item.team).order_by("-created_at").values_list(
            "id", "name", "sha256")),
    }


@transaction.atomic
def upload(actor, org, task, uploaded):
    require_module(actor, org, TASKS.key, lock=True)
    item = detail(actor, org, task)
    if item.accepted or not _assignment(actor, org, item):
        raise PermissionDenied
    require(actor, org, "files.read", item.team)
    if not uploaded:
        raise ValidationError("Выберите файл.")
    return storage.upload(actor, org, item.team, uploaded)


def submit(actor, org, task, *, base_revision, result, evidence):
    with transaction.atomic():
        require_module(actor, org, TASKS.key, lock=True)
        item = detail(actor, org, task)
        assignment = _assignment(actor, org, item)
        if not assignment:
            raise PermissionDenied
        require(actor, org, "files.read", item.team)
        if (type(base_revision) is not int or base_revision < 0 or not isinstance(evidence, UUID)
                or not isinstance(result, str) or not 1 <= len(result.strip()) <= 4000
                or "\0" in result):
            raise ValidationError("Заполните результат и выберите доказательство.")
        if item.accepted or item.revision != base_revision:
            raise ValidationError("Уже есть новая ревизия. Обновите карточку.", code="stale_revision")
        blob = _ready(actor, org, item.team).select_for_update().filter(pk=evidence).first()
        if not blob:
            raise PermissionDenied
        try:
            decrypt(blob)
        except Damaged:
            blob.state = State.DAMAGED
            blob.save(update_fields=["state"])
            record_change(actor, org, "file.damaged", blob.pk, item.team)
        else:
            row = Revision.objects.create(task_id=task, number=base_revision+1, result=result.strip(),
                                          assignment=assignment, evidence=blob, sha256=blob.sha256)
            record_change(actor, org, "tasks.submitted", task, row.pk, module=TASKS.key)
            return _info(row, True)
    # Keep the integrity incident even though the submission failed.
    raise PermissionDenied
