"""Manual verification of the expected result and final acceptance."""
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Max

from core.activations import require_module
from core.events.services import record_change
from core.identity.assurance import require_second_factor
from core.permissions.policy import allowed, principal, require
from core.storage.crypto import Damaged, decrypt
from core.storage.models import State
from .manifest import TASKS
from .models import Acceptance, Assignee, Review, Reviewer, Revision
from .services import _candidates, detail, leadership


@dataclass(frozen=True)
class ReviewInfo:
    id: UUID
    revision: int
    reviewer: UUID
    passed: bool
    criterion: str
    explanation: str
    created_at: datetime


def _info(row):
    return ReviewInfo(row.pk, row.revision.number, row.reviewer_id, row.passed,
                      row.criterion, row.explanation, row.created_at)


def _choices(actor, org, item):
    if item.team not in dict(leadership(actor, org)):
        raise PermissionDenied
    member = principal(actor, org)
    readers = _candidates(member, item.team, "files.read")
    excluded = Assignee.objects.filter(task_id=item.id).values("member_id")
    return _candidates(member, item.team).filter(pk__in=readers.values("pk")).exclude(
        member_id=item.author).exclude(member_id__in=excluded)


def _latest(item):
    return Review.objects.filter(revision__task_id=item.id, revision__number=item.revision,
                                 grant=Reviewer.objects.get(task_id=item.id).grant
                                 ).order_by("-sequence").first()


def controls(actor, org, item):
    if item.accepted:
        return {}
    member = principal(actor, org)
    result = {}
    if item.team in dict(leadership(actor, org)):
        result["reviewers"] = tuple(_choices(actor, org, item).order_by(
            "member__user__email").values_list("member_id", "member__user__email"))
    if item.reviewer == member.pk and item.revision and allowed(actor, org, "files.read", item.team):
        try:
            require_second_factor(actor)
        except PermissionDenied:
            result["needs_factor"] = True
        else:
            result["can_review"] = True
            last = _latest(item)
            if last and last.passed and last.criterion == item.expected_result:
                result["approved_review"] = last.pk
    return result


@transaction.atomic
def assign(actor, org, task, reviewer):
    require_module(actor, org, TASKS.key, lock=True)
    item = detail(actor, org, task)
    seat = _choices(actor, org, item).filter(member_id=reviewer).first()
    if not seat:
        raise PermissionDenied
    if item.accepted:
        raise ValidationError("Задача уже принята.", code="stale_revision")
    if item.reviewer != reviewer:
        Reviewer.objects.update_or_create(task_id=task, defaults={"seat": seat, "grant": uuid4()})
        record_change(actor, org, "tasks.reviewer_assigned", task, reviewer, module=TASKS.key)


def history(actor, org, task, *, window=None):
    detail(actor, org, task)
    rows = Review.objects.filter(revision__task_id=task).select_related("revision").order_by(
        "-revision__number", "-sequence")
    return tuple(_info(r) for r in (window.select(rows) if window else rows))


def _verified(actor, org, task, revision):
    require_module(actor, org, TASKS.key, lock=True)
    item = detail(actor, org, task)
    member = require(actor, org, "files.read", item.team)
    if member.pk != item.reviewer or member.pk == item.author or Assignee.objects.filter(
        task_id=task, member=member
    ).exists():
        raise PermissionDenied
    require_second_factor(actor)
    if item.accepted or type(revision) is not int or revision < 1 or revision != item.revision:
        raise ValidationError("Ревизия устарела или задача уже принята.", code="stale_revision")
    row = Revision.objects.select_related("evidence").get(task_id=task, number=revision)
    blob = row.evidence
    if (blob.organization_id != org or blob.team_id != item.team or blob.state != State.READY
            or blob.sha256 != row.sha256):
        raise PermissionDenied
    try:
        decrypt(blob)
    except Damaged:
        blob.state = State.DAMAGED
        blob.save(update_fields=["state"])
        record_change(actor, org, "file.damaged", blob.pk, item.team)
        return None
    return item, row


def check(actor, org, task, *, revision, passed, explanation):
    with transaction.atomic():
        verified = _verified(actor, org, task, revision)
        if verified:
            item, row = verified
            if (type(passed) is not bool or not isinstance(explanation, str)
                    or not 1 <= len(explanation.strip()) <= 2000 or "\0" in explanation):
                raise ValidationError("Укажите вывод проверки и пояснение.")
            last = row.review_set.aggregate(n=Max("sequence", default=0))["n"]
            review = Review.objects.create(
                revision=row, reviewer_id=item.reviewer, criterion=item.expected_result,
                grant=Reviewer.objects.get(task_id=task).grant, sequence=last+1,
                passed=passed, explanation=explanation.strip(),
            )
            record_change(actor, org, "tasks.checked", task, review.pk, module=TASKS.key)
            return _info(review)
    raise PermissionDenied


def accept(actor, org, task, *, revision, review):
    with transaction.atomic():
        verified = _verified(actor, org, task, revision)
        if verified:
            item, row = verified
            last = _latest(item)
            if (not last or last.pk != review or not last.passed or last.reviewer_id != item.reviewer
                    or last.criterion != item.expected_result):
                raise ValidationError("Нужна актуальная положительная проверка.", code="stale_revision")
            change = record_change(actor, org, "tasks.accepted", task, row.pk, module=TASKS.key)
            Acceptance.objects.create(task_id=task, review=last, change=change)
            return change.pk
    raise PermissionDenied
