import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import transaction
from django.utils.timezone import now

from core.identity.models import User
from core.events.services import record_change
from core.organizations.models import Membership, Rule
from core.permissions.policy import require
from .authentication import revoke_all
from .models import Ticket
from .security import digest


def _issue(email, minutes, **target):
    token = secrets.token_urlsafe(32)
    Ticket.objects.create(email=email, digest=digest(token),
                          expires=now() + timedelta(minutes=minutes), **target)
    title = "Восстановление пароля" if "user" in target else "Приглашение в организацию"
    transaction.on_commit(lambda: send_mail(
        title, f"One-time code ({minutes} min)\n{token}",
        settings.DEFAULT_FROM_EMAIL, [email],
    ))


@transaction.atomic
def request_reset(email):
    user = User.objects.filter(email=email, is_active=True).first()
    if user and user.has_usable_password():
        _issue(email, 30, user=user)
    return {"accepted": True}


def _password(user, value):
    if not value or len(value) > 1024:
        raise ValidationError("Некорректный пароль")
    validate_password(value, user)
    user.set_password(value)


@transaction.atomic
def reset(token, password):
    ticket = Ticket.objects.select_for_update().filter(
        digest=digest(token), user__isnull=False, organization=None, expires__gt=now(),
    ).first()
    if not ticket:
        raise PermissionDenied
    user = User.objects.select_for_update().filter(
        pk=ticket.user_id, email=ticket.email, is_active=True,
    ).first()
    if not user:
        raise PermissionDenied
    _password(user, password)
    user.save(update_fields=["password"])
    revoke_all(user)
    Ticket.objects.filter(user=user).delete()
    return {"changed": True}


@transaction.atomic
def invite(actor, org, email):
    issuer = require(actor, org, "members.manage")
    validate_email(email)
    Ticket.objects.filter(organization_id=org, email=email).delete()
    _issue(email, 1440, organization_id=org, issuer=issuer)
    return {"accepted": True}


@transaction.atomic
def accept(actor, token, password):
    ticket = Ticket.objects.select_for_update().filter(
        digest=digest(token), user=None, expires__gt=now(), organization__isnull=False,
        organization__archived_at=None,
        issuer__active=True, issuer__user__is_active=True,
    ).first()
    if not ticket or not Rule.objects.filter(
        role__assignment__member=ticket.issuer, role__organization_id=ticket.organization_id,
        role__system=True, action="members.manage", allow=True,
    ).exists():
        raise PermissionDenied
    user = User.objects.filter(email=ticket.email).first()
    if user:
        if not actor.is_authenticated or user.pk != actor.pk or not user.is_active:
            raise PermissionDenied
    else:
        if actor.is_authenticated:
            raise PermissionDenied
        user = User(email=ticket.email)
        _password(user, password)
        user.full_clean()
        user.save()
    member, created = Membership.objects.get_or_create(
        user=user, organization_id=ticket.organization_id,
    )
    if not member.active:
        raise PermissionDenied
    if created:
        record_change(user, ticket.organization_id, "invitation.accepted", member.pk, ticket.issuer_id)
    ticket.delete()
    return {"joined": True}
