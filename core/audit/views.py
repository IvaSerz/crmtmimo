from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from .services import history


@never_cache
@require_GET
def journal(request, org):
    try:
        rows = history(
            request.user, org,
            before=int(request.GET["before"]) if "before" in request.GET else None,
            correlation=UUID(request.GET["correlation"]) if "correlation" in request.GET else None,
        )
    except PermissionDenied:
        return JsonResponse({"error": "not_found"}, status=404)
    except (ValueError, ValidationError):
        return JsonResponse({"error": "invalid_input"}, status=400)
    return JsonResponse({"entries": rows})
