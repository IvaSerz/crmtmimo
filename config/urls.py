from django.db import DatabaseError, connection
from django.http import JsonResponse
from django.urls import include, path
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe
from core.audit.views import journal


@never_cache
@require_safe
def health(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except DatabaseError:
        return JsonResponse({"status": "unavailable"}, status=503)
    return JsonResponse({"status": "ok"})


urlpatterns = [
    path("", include("frontend.views")),
    path("api/v1/", include(("gateways.rest.urls", "api"), namespace="v1")),
    path("health/", health),
    path("auth/", include("core.accounts.views")),
    path("audit/<uuid:org>/", journal),
    path("files/", include("core.storage.views")),
]
