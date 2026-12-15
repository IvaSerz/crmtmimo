from datetime import timedelta

from django.core.exceptions import PermissionDenied
from django.utils.timezone import now

from .models import LoginSession


def require_second_factor(actor):
    stamp = now()
    if not LoginSession.objects.filter(
        user_id=actor.pk, session_id=getattr(actor, "_login_key", None),
        session__expire_date__gt=stamp, verified_at__lte=stamp,
        verified_at__gt=stamp - timedelta(minutes=15),
    ).exists():
        raise PermissionDenied("Требуется повторный вход со вторым фактором")
