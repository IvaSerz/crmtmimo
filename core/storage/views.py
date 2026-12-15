from dataclasses import asdict
from functools import wraps

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse, JsonResponse
from django.urls import path
from django.utils.http import content_disposition_header
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from . import services
from .crypto import KeyUnavailable


def private(view):
    @never_cache
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except PermissionDenied:
            return JsonResponse({"error": "not_found"}, status=404)
        except KeyUnavailable:
            return JsonResponse({"error": "temporarily_unavailable"}, status=503)
        except (ValidationError, ValueError):
            return JsonResponse({"error": "invalid_input"}, status=400)
    return wrapped


@private
@require_http_methods(["GET", "POST"])
def files(request, org, team):
    if request.method == "POST":
        uploaded = request.FILES.get("file")
        if not uploaded:
            raise ValidationError("Missing file")
        item = services.upload(request.user, org, team, uploaded)
        return JsonResponse(asdict(item), status=202)
    items = services.listing(request.user, org, team, offset=int(request.GET.get("offset", "0")))
    return JsonResponse({"files": [asdict(item) for item in items]})


@private
@require_GET
def download(request, org, team, file_id):
    return attachment(*services.download(request.user, org, team, file_id))


def attachment(info, content):
    response = HttpResponse(content, content_type="application/octet-stream")
    response["Content-Disposition"] = content_disposition_header(True, info.name)
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    response["X-Content-Type-Options"] = "nosniff"
    return response


urlpatterns = [
    path("<uuid:org>/<uuid:team>/", files),
    path("<uuid:org>/<uuid:team>/<uuid:file_id>/", download),
]
