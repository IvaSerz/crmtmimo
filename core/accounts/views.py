from uuid import UUID

from django.contrib.auth import logout
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import redirect, render
from django.urls import path
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_POST

from . import authentication as auth, tickets
from .security import within_limits
from core.organizations.services import workspaces
from core.permissions.policy import allowed


def _page(request, result=None, status_code=200):
    context = dict(result or {})
    if request.user.is_authenticated:
        context.update(auth.sessions(request))
        context["organizations"] = [
            row for row in workspaces(request.user)
            if allowed(request.user, row.id, "members.manage")
        ]
    response = render(request, "accounts/access.html", context, status=status_code)
    response["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; form-action 'self'; "
        "base-uri 'none'; frame-ancestors 'none'"
    )
    return response


@never_cache
@require_GET
def home(request):
    return _page(request)


@never_cache
@require_GET
def status(request):
    return JsonResponse({"csrf": get_token(request), "authenticated": request.user.is_authenticated})


@never_cache
@require_GET
def sessions(request):
    if not request.user.is_authenticated:
        return JsonResponse({"error": "login_required"}, status=401)
    return JsonResponse(auth.sessions(request))


def _id(value):
    try:
        return UUID(value)
    except ValueError:
        raise ValidationError("Некорректный идентификатор") from None


@sensitive_post_parameters()
@never_cache
@require_POST
def submit(request, action):
    data = request.POST

    def respond(payload, status=200):
        if data.get("html") == "1":
            if payload.get("step") == "authenticated" and not payload.get("backup_codes"):
                return redirect("/")
            return _page(request, payload, status)
        return JsonResponse(payload, status=status)

    email = data.get("email", "").strip().lower()
    password = data.get("password", "")
    token = data.get("token", "").strip()
    if action == "logout":
        logout(request)
        return respond({"authenticated": False})
    if action in ("revoke", "invite", "codes") and not request.user.is_authenticated:
        return respond({"error": "login_required"}, status=401)
    subject = {
        "login": email, "reset": email,
        "setup": request.session.get("pending"), "verify": request.session.get("pending"),
        "invite": request.user.pk, "revoke": request.user.pk, "codes": request.user.pk,
    }.get(action, token)
    if not within_limits(request, action, subject):
        return respond({"error": "rate_limited"}, status=429)
    try:
        if action == "login":
            result = auth.begin(request, email, password, data.get("enroll") == "1")
        elif action == "setup":
            result = auth.setup(request, token)
        elif action == "verify":
            result = auth.verify(request, data.get("code", "").strip())
        elif action == "reset":
            result = tickets.request_reset(email)
        elif action == "reset-confirm":
            result = tickets.reset(token, password)
        elif action == "invite":
            result = tickets.invite(request.user, _id(data.get("organization", "")), email)
        elif action == "accept":
            result = tickets.accept(request.user, token, password)
        elif action == "codes":
            result = auth.replace_codes(request.user, password)
        else:
            result = auth.revoke(request, _id(data.get("id", "")))
    except PermissionDenied:
        step = {"setup": "email", "verify": "factor"}.get(action)
        return respond({"error": "access_denied", "step": step}, status=403)
    except ValidationError:
        return respond({"error": "invalid_input"}, status=400)
    return respond(result)


urlpatterns = [path("", home), path("session/", status), path("sessions/", sessions)] + [
    path(f"{action}/", submit, {"action": action})
    for action in ("login", "logout", "setup", "verify", "reset", "reset-confirm",
                   "invite", "accept", "revoke", "codes")
]
