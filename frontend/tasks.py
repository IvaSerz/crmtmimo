from uuid import UUID

from django.core.exceptions import ValidationError
from django.shortcuts import redirect

from core.organizations import services
from core.paging import Window
from core.storage.crypto import KeyUnavailable
from modules.tasks import metrics, reviews, revisions, services as tasks


def card(ctx, request, org, pk):
    user = request.user
    url = f"{ctx['base']}tasks/?task={pk}"
    if request.method == "POST":
        try:
            action = request.POST.get("action")
            if action == "reviewer":
                reviews.assign(user, org, pk, UUID(request.POST.get("reviewer", "")))
                return redirect(url)
            if action == "check":
                reviews.check(user, org, pk, revision=int(request.POST.get("revision", "")),
                              passed={"yes": True, "no": False}.get(request.POST.get("passed")),
                              explanation=request.POST.get("explanation"))
                return redirect(url)
            if action == "accept":
                reviews.accept(user, org, pk, revision=int(request.POST.get("revision", "")),
                               review=UUID(request.POST.get("review", "")))
                return redirect(url)
            if action == "upload":
                revisions.upload(user, org, pk, request.FILES.get("file"))
                return redirect(url+"&uploaded=1")
            revisions.submit(user, org, pk, base_revision=int(request.POST.get("base_revision", "")),
                             evidence=UUID(request.POST.get("evidence", "")),
                             result=request.POST.get("result"))
            return redirect(url)
        except ValidationError as exc:
            if getattr(exc, "code", None) == "stale_revision":
                ctx.update(status=409, error=exc.messages[0])
            elif action == "check":
                ctx["error"] = exc.messages[0]
            else:
                ctx["error"] = "Проверьте результат, формат файла, размер и доступную квоту."
        except KeyUnavailable:
            ctx.update(status=503, error="Хранилище временно недоступно.")
    item = tasks.detail(user, org, pk)
    people = {m.id: m.email for m in services.members(user, org, team=item.team)}
    number = int(request.GET.get("page", "1"))
    if not 1 <= number <= 10000000:
        raise ValueError
    window = Window(offset=(number-1)*10, limit=10)
    rows = revisions.history(user, org, pk, window=window)
    ctx.update(reviews.controls(user, org, item))
    ctx.update(reviewer_name=people.get(item.reviewer),
               checks=[(r, people.get(r.reviewer, "Бывший участник"))
                       for r in reviews.history(user, org, pk, window=Window(limit=10))])
    ctx.update(item=item, assignees=[people[m] for m in item.assignees if m in people],
               options=revisions.options(user, org, pk), card_url=url,
               history=[(row, people.get(row.author, "Бывший участник")) for row in rows],
               newer=number-1, older=number+1 if window.count > number*10 else None)


def task_page(ctx, request, org):
    user = request.user
    if "task" in request.GET:
        return card(ctx, request, org, UUID(request.GET["task"]))
    if request.method == "POST":
        team = UUID(request.POST.get("team", ""))
        try:
            pk = tasks.create(user, org, team=team, title=request.POST.get("title"),
                              expected_result=request.POST.get("expected_result"),
                              assignees=[UUID(v) for v in request.POST.getlist("assignees")])
        except ValidationError as exc:
            ctx["error"] = exc.messages[0]
        else:
            return redirect(f"{ctx['base']}tasks/?task={pk}")
    elif "new" in request.GET:
        teams = tasks.leadership(user, org)
        ctx.update(choosing=True, choices=teams)
        if "team" not in request.GET and len(teams) != 1:
            return
        team = UUID(request.GET["team"]) if "team" in request.GET else teams[0][0]
    else:
        ctx["can_assign"] = bool(tasks.leadership(user, org))
        ctx["month_count"] = metrics.month_to_date(user, org)
        return
    ctx.update(new_team=services.team_info(user, org, team),
               candidates=tasks.candidates(user, org, team),
               selected=request.POST.getlist("assignees"))
