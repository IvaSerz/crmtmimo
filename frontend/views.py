"""Workspace presentation. All tenant data comes from authorized service calls."""
from pathlib import Path
from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError
from django.http import FileResponse, Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import path
from django.utils.timezone import now
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from core import activations
from core.audit.services import history
from core.identity.assurance import require_second_factor
from core.objects.services import objects
from core.organizations import commands, services
from core.paging import Window
from core.permissions.policy import allowed, file_teams, readable_teams
from core.storage.services import listing
from modules.directory.services import entries
from modules.tasks import services as tasks
from modules.tasks.manifest import TASKS
from .tasks import task_page

EVENTS = {
    "tasks.reviewer_assigned": "Назначен проверяющий",
    "tasks.checked": "Проверена ревизия", "tasks.accepted": "Задача принята",
    "tasks.submitted": "Сдана ревизия задачи",
    "tasks.created": "Поставлена задача", "tasks.assigned": "Назначен исполнитель",
    "organization.created": "Создана организация", "team.created": "Создана команда",
    "team.joined": "Изменён состав команды", "member.added": "Добавлен участник",
    "member.removed": "Исключён участник", "role.granted": "Назначена роль",
    "role.created": "Создана роль", "module.enabled": "Включён модуль",
    "module.disabled": "Отключён модуль", "object.registered": "Объект зарегистрирован",
    "directory.profile_changed": "Обновлён профиль команды",
}


@require_safe
def asset(request, name):
    if name not in {"app.css", "app.js", "theme.js", "mark.svg", "wave.svg"}:
        raise Http404
    return FileResponse((Path(__file__).parent / "static" / name).open("rb"))


def page(request, template, context, status=200):
    response = render(request, template, context, status=status)
    response["Content-Security-Policy"] = (
        "default-src 'self'; object-src 'none'; form-action 'self'; "
        "base-uri 'none'; frame-ancestors 'none'"
    )
    return response


def can_create(user):
    if user.has_perm("organizations.add_organization"):
        try:
            require_second_factor(user)
            return True
        except PermissionDenied:
            pass
    return False


@never_cache
@require_http_methods(["GET", "POST"])
def home(request):
    user = request.user
    if not user.is_authenticated:
        return redirect("/auth/")
    if request.method == "POST":
        try:
            org = commands.create_organization(user, request.POST.get("name", ""), user.pk)
        except ValidationError:
            return HttpResponseBadRequest("Название должно содержать от 1 до 160 символов.")
        return redirect("workspace", org, "overview")
    spaces = services.workspaces(user)
    if spaces:
        return redirect("workspace", spaces[0].id, "overview")
    return page(request, "empty.html", {"create_org": can_create(user)})


def navigation(user, org):
    nav = {"overview": ("Обзор", "layout-dashboard")}
    create = allowed(user, org, "teams.create")
    visible = readable_teams(user, org).exists()
    if visible or create:
        nav["teams"] = ("Команды", "users")
    if allowed(user, org, "members.read"):
        nav["members"] = ("Участники", "contact")
    if visible:
        nav["objects"] = ("Реестр объектов", "boxes")
        if file_teams(user, org).exists():
            nav["files"] = ("Файлы", "folder")
        enabled = activations.active_modules(user, org)
        if TASKS.key in enabled and tasks.accessible(user, org):
            nav[TASKS.key] = (TASKS.navigation[0][0], "layers")
        if "directory" in enabled:
            nav["directory"] = ("Справочник", "book-open")
    admin = {}
    for key, title, icon, action in (
        ("roles", "Роли", "shield-check", "roles.manage"),
        ("modules", "Модули", "blocks", "modules.manage"),
        ("audit", "Журнал аудита", "history", "audit.read"),
    ):
        if allowed(user, org, action):
            admin[key] = (title, icon)
    return nav, admin, create


def events(user, org, window):
    return [dict(row, label=EVENTS.get(row["action"], row["action"]))
            for row in history(user, org, window=window)]


def overview(ctx, user, org):
    metrics = {}
    for key, load in (("teams", services.teams), ("members", services.members),
                      ("objects", objects)):
        if key in ctx["nav"]:
            window = Window(limit=5)
            ctx[key] = load(user, org, window=window)
            metrics[key] = (*ctx["nav"][key], window.count)
    ctx["metrics"] = metrics
    if "audit" in ctx["admin"]:
        ctx["events"] = events(user, org, Window(limit=5))


def collection(ctx, request, org, key):
    user = request.user
    q = request.GET.get("q", "").strip()[:120]
    number = int(request.GET.get("page", "1"))
    if not 1 <= number <= 10000000:
        raise Http404
    w = Window(offset=(number - 1) * 25)
    team = UUID(request.GET["team"]) if "team" in request.GET else None
    ctx.update(q=q, searchable=key in {"teams", "members", "roles", "directory", "tasks"})
    if key in ("teams", "files") and team:
        ctx["team"] = services.team_info(user, org, team)
        ctx.update(title=ctx["team"].name, searchable=True)
        if key == "teams":
            key = "members"
            rows = services.members(user, org, team=team, q=q, window=w)
        else:
            rows = listing(user, org, team, q=q, window=w)
    elif key == "files":
        rows = [services.TeamInfo(*row) for row in w.select(file_teams(user, org))]
        key = "teams"
    elif key == "modules":
        rows = w.select(activations.configuration(user, org))
    elif key == "audit":
        rows = events(user, org, w)
    elif key == "objects":
        rows = objects(user, org, window=w)
    else:
        load = {"tasks": tasks.listing, "teams": services.teams, "members": services.members,
                "roles": services.roles, "directory": entries}[key]
        rows = load(user, org, q=q, window=w)
    ctx.update(rows=rows, kind=key, total=w.count, number=number,
               previous=number - 1, more=w.offset + w.limit < w.count)


@never_cache
@require_http_methods(["GET", "POST"])
def workspace(request, org, section):
    user = request.user
    if not user.is_authenticated:
        if request.headers.get("HX-Request"):
            return HttpResponse(headers={"HX-Redirect": "/auth/"})
        return redirect("/auth/")
    try:
        current = services.workspace(user, org)
        nav, admin, create = navigation(user, org)
        sections = nav | admin
        if section not in sections and section != "search":
            raise Http404
        ctx = dict(org=current, nav=nav, admin=admin, section=section,
                   base=f"/w/{org}/", create_team=create)
        if section == "tasks":
            response = task_page(ctx, request, org)
            if response:
                return response
        elif request.method == "POST":
            if section != "teams" or not create:
                raise PermissionDenied
            try:
                commands.create_team(user, org, request.POST.get("name", ""))
            except (ValidationError, IntegrityError):
                ctx["error"] = "Проверьте название. Возможно, такая команда уже есть."
            else:
                return redirect("workspace", org, "teams")
        if section == "search":
            query = request.GET.get("q", "").strip()[:120]
            ctx["matches"] = {k: v for k, v in sections.items()
                              if query.casefold() in v[0].casefold()}
            if query and "teams" in nav:
                ctx["found"] = services.teams(user, org, q=query, window=Window(limit=10))
            if query and "members" in nav:
                ctx["people"] = services.members(user, org, q=query, window=Window(limit=10))
            if query and "tasks" in nav:
                ctx["tasks"] = tasks.listing(user, org, q=query, window=Window(limit=10))
            return page(request, "matches.html", ctx)
        ctx.update(spaces=services.workspaces(user), create_org=can_create(user),
                   title=sections[section][0], today=now())
        if section == "overview":
            overview(ctx, user, org)
        elif not any(k in ctx for k in ("item", "choosing", "new_team")):
            collection(ctx, request, org, section)
        return page(request, "workspace.html", ctx, ctx.get("status", 400 if "error" in ctx else 200))
    except (PermissionDenied, ValueError):
        raise Http404 from None


urlpatterns = [
    path("", home),
    path("assets/<str:name>", asset),
    path("w/<uuid:org>/<slug:section>/", workspace, name="workspace"),
]
