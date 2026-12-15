"""Read the authoritative decision ledger. Delivery attempts never enter the formula."""
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from uuid import UUID, uuid4

from django.core import signing
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils.timezone import is_aware, now

from core.contracts import Context, Measurement, Page, Reference
from .models import Acceptance
from .services import _task_scope


def _decisions(actor, ctx, start=None, end=None):
    if not actor.is_authenticated or actor.pk != ctx.actor:
        raise PermissionDenied
    scope = _task_scope(actor, ctx.organization, metrics=True)
    rows = Acceptance.objects.filter(
        task_id__in=scope.values("pk"), change__organization_id=ctx.organization,
    ).order_by("-change__seal__position")
    if start is not None or end is not None:
        if (not all(isinstance(d, datetime) and is_aware(d) for d in (start, end))
                or start >= end):
            raise ValidationError("Укажите начало и конец периода с часовым поясом.")
        rows = rows.filter(created_at__gte=start, created_at__lt=end)
    return rows


class Acceptances:
    key = "tasks.acceptances"
    version = "1.0.0"
    fields = MappingProxyType({"title": "string", "team_id": "uuid", "accepted_at": "datetime"})
    _columns = {"title": "task__title", "team_id": "task__team_id", "accepted_at": "created_at"}

    def __init__(self, actor, *, limit=25, start=None, end=None):
        self.actor = actor
        self.limit = limit
        self.start = start
        self.end = end

    @transaction.atomic
    def read(self, ctx: Context, fields: tuple[str, ...], cursor: str | None) -> Page:
        rows = _decisions(self.actor, ctx, self.start, self.end)
        if (not fields or len(set(fields)) != len(fields) or set(fields) - self.fields.keys()
                or type(self.limit) is not int or not 1 <= self.limit <= 100):
            raise ValidationError("Недопустимый набор полей или размер страницы.")
        binding = [str(ctx.organization), str(ctx.actor), list(fields), self.limit,
                   str(self.start), str(self.end)]
        salt = self.key + "." + self.version
        if cursor is None:
            snapshot = uuid4()
        else:
            try:
                payload = signing.loads(cursor, salt=salt, max_age=900)
            except signing.BadSignature:
                raise ValidationError("Курсор недействителен.") from None
            if payload["scope"] != binding:
                raise ValidationError("Курсор относится к другому запросу.")
            snapshot = UUID(payload["snapshot"])
            # Resolve the boundary under current permissions. Never expose audit positions.
            anchor = rows.filter(task_id=payload["after"]).values_list(
                "change__seal__position", flat=True).first()
            if anchor is None:
                raise PermissionDenied
            rows = rows.filter(change__seal__position__lt=anchor)
        columns = [self._columns[f] for f in fields]
        data = list(rows.values_list("task_id", "review__revision__number", *columns)[:self.limit+1])
        following = None
        if len(data) > self.limit:
            data.pop()
            following = signing.dumps({"scope": binding, "snapshot": str(snapshot),
                                       "after": str(data[-1][0])}, salt=salt)
        return Page(snapshot, tuple(
            (Reference(pk, revision), {f: str(v) if isinstance(v, UUID) else v
                                       for f, v in zip(fields, values)})
            for pk, revision, *values in data
        ), following)


class AcceptedCount:
    key = "accepted_count"
    version = "1.0.0"

    def __init__(self, actor):
        self.actor = actor

    @transaction.atomic
    def compute(self, ctx: Context, start: datetime, end: datetime) -> Measurement:
        if start is None or end is None:
            raise ValidationError("Период обязателен.")
        rows = _decisions(self.actor, ctx, start, end)
        # Acceptance.task is the primary key. One row is exactly one accepted task.
        refs = tuple(Reference(pk, revision) for pk, revision in
                     rows.values_list("task_id", "review__revision__number"))
        return Measurement(Decimal(len(refs)), "tasks", self.version, refs, end <= now())


def month_to_date(actor, org):
    end = now()
    start = end.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    try:
        return _decisions(actor, Context(org, actor.pk, uuid4())).filter(
            created_at__gte=start, created_at__lt=end).count()
    except PermissionDenied:
        return None
