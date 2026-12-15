"""Short-lived, revocable task delegation. No SDK dependency."""
from datetime import timedelta
import secrets
from uuid import UUID

from django.contrib.auth import HASH_SESSION_KEY, SESSION_KEY
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils.timezone import now

from core.accounts.models import Device
from core.accounts.security import digest, privileged
from core.events.services import record_change
from core.identity.models import LoginSession
from core.permissions.policy import principal
from modules.tasks import services as tasks
from .models import Grant

SCOPES = ("tasks.list", "tasks.get")


@transaction.atomic
def issue(actor, org, *, scopes, task_ids):
    principal(actor, org, lock=True)
    if (not scopes or set(scopes) - set(SCOPES) or len(set(scopes)) != len(scopes)
            or not 1 <= len(task_ids) <= 25 or len(set(task_ids)) != len(task_ids)):
        raise ValidationError("Invalid delegation")
    login = LoginSession.objects.select_related("session").filter(
        user=actor, session_id=getattr(actor, "_login_key", None), session__expire_date__gt=now(),
    ).first()
    if not login or len(tasks.delegated_rows(actor, org, task_ids)) != len(task_ids):
        raise PermissionDenied
    token = secrets.token_urlsafe(32)
    grant = Grant.objects.create(
        login=login, organization_id=org, digest=digest(token), scopes=list(scopes),
        tasks=[str(pk) for pk in task_ids],
        expires_at=min(now()+timedelta(minutes=15), login.session.expire_date),
    )
    record_change(actor, org, "agent.issued", grant.pk)
    return {"id": grant.pk, "token": token, "expires_at": grant.expires_at,
            "scopes": grant.scopes, "remaining": grant.remaining}


def active(actor, org):
    principal(actor, org)
    return list(Grant.objects.filter(
        login__user=actor, organization_id=org, expires_at__gt=now(), remaining__gt=0,
    ).exclude(scopes=[]).order_by("expires_at").values("id", "scopes", "expires_at", "remaining", "tasks"))


@transaction.atomic
def revoke(actor, org, grant_id, scope=None):
    principal(actor, org, lock=True)
    grant = Grant.objects.select_for_update().filter(
        pk=grant_id, organization_id=org, login__user=actor,
    ).first()
    if not grant or (scope is not None and scope not in SCOPES):
        raise PermissionDenied
    if grant.scopes and (scope is None or scope in grant.scopes):
        grant.scopes = [] if scope is None else [s for s in grant.scopes if s != scope]
        grant.save(update_fields=["scopes"])
        record_change(actor, org, "agent.revoked" if scope is None else "agent.revoked."+scope, grant.pk)


def authenticate(token, *, lock=False):
    if len(token) != 43 or not token.isascii():
        raise PermissionDenied
    rows = Grant.objects.select_related("login__user", "login__session")
    if lock:
        rows = rows.select_for_update()
    grant = rows.filter(digest=digest(token), expires_at__gt=now(), remaining__gt=0,
                        login__session__expire_date__gt=now(), login__user__is_active=True).first()
    if not grant or not grant.scopes:
        raise PermissionDenied
    login = grant.login
    actor = login.user
    session = login.session.get_decoded()
    if (session.get(SESSION_KEY) != str(actor.pk)
            or not secrets.compare_digest(session.get(HASH_SESSION_KEY, ""), actor.get_session_auth_hash())
            or (not login.verified_at and (privileged(actor) or Device.objects.filter(user=actor).exists()))):
        raise PermissionDenied
    actor._login_key = login.session_id
    principal(actor, grant.organization_id)
    return actor, grant


@transaction.atomic
def read(token, scope=None, task=None):
    actor, grant = authenticate(token, lock=True)
    org = grant.organization_id
    if scope is None:
        return {"scopes": grant.scopes if tasks.delegated_rows(actor, org, grant.tasks) else []}
    if scope not in SCOPES or scope not in grant.scopes:
        raise PermissionDenied
    if scope == "tasks.list":
        result = {"tasks": tasks.delegated_rows(actor, org, grant.tasks)}
    else:
        if not isinstance(task, UUID) or str(task) not in grant.tasks:
            raise PermissionDenied
        item = tasks.detail(actor, org, task)
        result = {"id": item.id, "title": item.title, "expected_result": item.expected_result,
                  "revision": item.revision, "accepted": item.accepted}
    grant.remaining -= 1
    grant.save(update_fields=["remaining"])
    record_change(actor, org, "agent."+scope, grant.pk, task)
    return result
