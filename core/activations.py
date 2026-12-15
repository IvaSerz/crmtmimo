"""Tenant-scoped module switches. Only deployment code supplies manifests."""
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Max

from core.events.services import record_change
from core.organizations.models import ModuleActivation, ModuleTransition
from core.permissions.policy import principal, require
from core.registry import activation_order


@dataclass(frozen=True)
class ModuleState:
    key: str
    version: str
    enabled: bool


@dataclass(frozen=True)
class Change:
    id: UUID
    actor: UUID
    at: datetime
    state: ModuleState


def _enabled(org):
    return set(ModuleActivation.objects.filter(
        organization_id=org, enabled=True,
    ).values_list("key", flat=True))


def _validate(keys):
    try:
        return activation_order(settings.MODULE_CATALOG, keys)
    except ValueError as exc:
        raise ValidationError(str(exc), code="invalid_module_graph") from exc


def configuration(actor, org: UUID) -> tuple[ModuleState, ...]:
    require(actor, org, "modules.manage", lock=False)
    active = _enabled(org)
    _validate(active)
    return tuple(
        ModuleState(item.key, item.version, item.key == "core" or item.key in active)
        for item in settings.MODULE_CATALOG
    )


def active_modules(actor, org: UUID, *, lock=False) -> tuple[str, ...]:
    principal(actor, org, lock=lock)
    try:
        return _validate(_enabled(org))
    except ValidationError:
        raise PermissionDenied from None


def require_module(actor, org: UUID, key: str, *, lock=False) -> None:
    """Additional gate, never a substitute for resource permissions."""
    if key not in active_modules(actor, org, lock=lock):
        raise PermissionDenied


@transaction.atomic
def set_enabled(actor, org: UUID, key: str, enabled: bool) -> bool:
    """Return whether a transition occurred. Never cascade implicitly."""
    require(actor, org, "modules.manage")
    manifest = next((m for m in settings.MODULE_CATALOG if m.key == key), None)
    if manifest is None or key == "core" or type(enabled) is not bool:
        raise ValidationError("Недопустимый модуль или состояние")
    active = _enabled(org)
    proposed = active | {key} if enabled else active - {key}
    _validate(proposed)
    if proposed == active:
        return False

    switch, _ = ModuleActivation.objects.update_or_create(
        organization_id=org, key=key, defaults={"enabled": enabled},
    )
    change = record_change(actor, org, "module.enabled" if enabled else "module.disabled", switch.pk)
    # The organization lock also serializes ordinals when timestamps coincide.
    latest = ModuleTransition.objects.filter(change__organization_id=org).aggregate(
        last=Max("ordinal", default=0),
    )
    ModuleTransition.objects.create(
        change=change, key=key, version=manifest.version, enabled=enabled, ordinal=latest["last"] + 1,
    )
    return True


def history(actor, org: UUID, *, offset: int = 0, limit: int = 50, window=None) -> tuple[Change, ...]:
    require(actor, org, "modules.manage", lock=False)
    if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 100:
        raise ValidationError("Недопустимые параметры страницы")
    rows = ModuleTransition.objects.filter(
        change__organization_id=org,
    ).select_related("change").order_by("-ordinal", "-change__created_at", "-change_id")
    return tuple(
        Change(row.change_id, row.change.actor_id, row.change.created_at,
               ModuleState(row.key, row.version, row.enabled))
        for row in (window.select(rows) if window else rows[offset:offset + limit])
    )
