from dataclasses import dataclass
from typing import Callable

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db.models import F

from core.contracts import Event


@dataclass(frozen=True)
class Consumer:
    key: str
    module: str
    kinds: tuple[str, ...]
    handle: Callable[[Event], None]
    authorize: Callable[[object, Event], bool] | None = None
    versions: tuple[int, ...] = (1,)


def _count(event):
    from .models import EventCount

    row, _ = EventCount.objects.get_or_create(
        organization_id=event.context.organization, kind=event.kind,
    )
    EventCount.objects.filter(pk=row.pk).update(count=F("count") + 1)


COUNTER = Consumer("core.event_count", "core", ("*",), _count)


def registry():
    result = {}
    modules = {m.key for m in settings.MODULE_CATALOG}
    for item in (COUNTER, *settings.JOB_CONSUMERS):
        if (item.key in result or item.module not in modules or len(item.key) > 96
                or not item.key.startswith(item.module + ".") or not callable(item.handle)
                or not item.kinds or not item.versions
                or (item is not COUNTER and not callable(item.authorize))):
            raise ImproperlyConfigured("Invalid or duplicate queue consumer")
        result[item.key] = item
    return result
