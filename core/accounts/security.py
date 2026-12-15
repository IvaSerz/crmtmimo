from datetime import timedelta
from hashlib import sha256

from django.contrib.auth import logout
from django.db import transaction
from django.utils.timezone import now

from core.identity.models import LoginSession
from core.organizations.models import Rule
from .models import Device, RateBucket


def digest(value):
    return sha256(value.encode()).hexdigest()


def privileged(user):
    return (user.is_staff or user.is_superuser or user.has_perm("organizations.add_organization")
            or Rule.objects.filter(
                role__assignment__member__user=user, role__assignment__member__active=True,
                role__organization__archived_at=None, allow=True,
                action__in=("roles.manage", "members.manage", "modules.manage", "audit.read",
                            "teams.create", "teams.manage"),
            ).exists())


class SessionGuard:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if user.is_authenticated:
            key = request.session.session_key
            row = LoginSession.objects.filter(user=user, session_id=key).first()
            if not row or (not row.verified_at and (
                privileged(user) or Device.objects.filter(user=user).exists()
            )):
                logout(request)
            else:
                user._login_key = key
        return self.get_response(request)


@transaction.atomic
def within_limits(request, action, subject):
    stamp = now()
    permitted = True
    for kind, value, limit in (
        ("ip", request.META.get("REMOTE_ADDR", ""), 60), ("subject", subject, 8),
    ):
        bucket, _ = RateBucket.objects.select_for_update().get_or_create(
            key=digest(f"{action}:{kind}:{value}"),
            defaults={"expires": stamp + timedelta(minutes=5)},
        )
        if bucket.expires <= stamp:
            bucket.count = 0
            bucket.expires = stamp + timedelta(minutes=5)
        if bucket.count >= limit:
            permitted = False
        else:
            bucket.count += 1
            bucket.save()
        if not permitted:
            break
    return permitted
