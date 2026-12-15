import secrets
from datetime import timedelta

import pyotp
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.sessions.models import Session
from django.core.exceptions import PermissionDenied
from django.core.mail import send_mail
from django.db import transaction
from django.utils.timezone import now

from core.identity.models import LoginSession, User
from core.identity.assurance import require_second_factor
from .models import BackupCode, Device
from .security import digest, privileged


def _cipher():
    if not settings.TOTP_KEY:
        raise PermissionDenied
    return Fernet(settings.TOTP_KEY)


def _seal(user, secret):
    return _cipher().encrypt(f"{user.pk}:{secret}".encode())


def _open(user, ciphertext):
    try:
        owner, secret = _cipher().decrypt(bytes(ciphertext)).decode().split(":")
    except (InvalidToken, ValueError):
        raise PermissionDenied from None
    if owner != str(user.pk):
        raise PermissionDenied
    return secret


def revoke_all(user):
    keys = LoginSession.objects.filter(user=user).values_list("session_id", flat=True)
    Session.objects.filter(pk__in=keys).delete()


def _finish(request, user, verified):
    request.session.flush()
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    request.session.save()
    LoginSession.objects.create(
        user=user, session_id=request.session.session_key,
        verified_at=now() if verified else None,
    )
    request.user._login_key = request.session.session_key
    return {"step": "authenticated"}


def begin(request, email, password, enroll=False):
    if request.user.is_authenticated or not password or len(password) > 1024:
        raise PermissionDenied
    user = authenticate(request, email=email, password=password)
    if user is None:
        raise PermissionDenied
    request.session.flush()
    enrolled = Device.objects.filter(user=user).exists()
    if not enrolled and not enroll and not privileged(user):
        with transaction.atomic():
            return _finish(request, user, False)
    request.session["pending"] = str(user.pk)
    request.session["password_stamp"] = user.get_session_auth_hash()
    request.session["deadline"] = now().timestamp() + 300
    if enrolled:
        return {"step": "factor"}
    _cipher()
    token = secrets.token_urlsafe(24)
    request.session["mail_digest"] = digest(token)
    send_mail("Подтверждение настройки TOTP", f"Setup code (5 min)\n{token}",
              settings.DEFAULT_FROM_EMAIL, [user.email])
    return {"step": "email"}


def _pending(request):
    if request.user.is_authenticated or request.session.get("deadline", 0) <= now().timestamp():
        raise PermissionDenied
    user = User.objects.select_for_update().filter(
        pk=request.session.get("pending"), is_active=True,
    ).first()
    if not user or user.get_session_auth_hash() != request.session.get("password_stamp"):
        raise PermissionDenied
    return user


@transaction.atomic
def setup(request, token):
    user = _pending(request)
    if not secrets.compare_digest(request.session.get("mail_digest", ""), digest(token)):
        raise PermissionDenied
    if Device.objects.filter(user=user).exists():
        raise PermissionDenied
    request.session.cycle_key()
    del request.session["mail_digest"]
    secret = pyotp.random_base32()
    request.session["candidate"] = _seal(user, secret).decode()
    return {"step": "confirm", "secret": secret,
            "uri": pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name="KAIRO")}


def _backup_codes(user):
    BackupCode.objects.filter(user=user).delete()
    codes = [secrets.token_hex(16) for _ in range(8)]
    BackupCode.objects.bulk_create([BackupCode(user=user, digest=digest(c)) for c in codes])
    return codes


@transaction.atomic
def replace_codes(user, password):
    require_second_factor(user)
    if not user.check_password(password):
        raise PermissionDenied
    return {"backup_codes": _backup_codes(user)}


def _step(secret, code):
    step = int(now().timestamp()) // 30
    if not code.isascii() or not secrets.compare_digest(pyotp.TOTP(secret).at(step * 30), code):
        raise PermissionDenied
    return step


@transaction.atomic
def verify(request, code):
    user = _pending(request)
    device = Device.objects.select_for_update().filter(user=user).first()
    if "candidate" in request.session:
        if device:
            raise PermissionDenied
        ciphertext = request.session["candidate"].encode()
        step = _step(_open(user, ciphertext), code)
        Device.objects.create(user=user, ciphertext=ciphertext, last_step=step)
        revoke_all(user)
        return {**_finish(request, user, True), "backup_codes": _backup_codes(user)}
    if not device or "mail_digest" in request.session:
        raise PermissionDenied
    if len(code) == 32:
        consumed, _ = BackupCode.objects.filter(user=user, digest=digest(code)).delete()
        if not consumed:
            raise PermissionDenied
    else:
        step = _step(_open(user, device.ciphertext), code)
        if not Device.objects.filter(pk=user.pk, last_step__lt=step).update(last_step=step):
            raise PermissionDenied
    return _finish(request, user, True)


def sessions(request, *, window=None):
    rows = LoginSession.objects.filter(user=request.user, session__expire_date__gt=now())
    rows = rows.select_related("session").order_by("-created_at", "pk")
    return {"sessions": [
        {"id": row.pk, "current": row.session_id == request.session.session_key,
         "started": row.created_at, "expires": row.session.expire_date,
         "verified": row.verified_at is not None}
        for row in (window.select(rows) if window else rows)
    ]}


@transaction.atomic
def revoke(request, public_id):
    row = LoginSession.objects.filter(user=request.user, pk=public_id).first()
    if not row:
        raise PermissionDenied
    if row.session_id == request.session.session_key:
        logout(request)
    else:
        row.session.delete()
    return {"revoked": True}
