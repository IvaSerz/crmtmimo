from django.conf import settings
from django.http import JsonResponse
from django.utils.cache import add_never_cache_headers

from core.audit.services import correlation_scope


class ApiBoundary:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path_info.startswith("/api/"):
            return self.get_response(request)
        from .errors import payload

        with correlation_scope() as trace:
            request.api_trace = trace
            try:
                length = int(request.META.get("CONTENT_LENGTH") or "0")
            except ValueError:
                length = -1
            if length < 0:
                response = JsonResponse(payload(400, trace), status=400)
            elif request.content_type != "multipart/form-data" and length > settings.DATA_UPLOAD_MAX_MEMORY_SIZE:
                response = JsonResponse(payload(413, trace), status=413)
            else:
                response = self.get_response(request)
            # Normalize routing, middleware and Django errors outside DRF too.
            if response.status_code >= 400 and not hasattr(response, "accepted_renderer"):
                response = JsonResponse(payload(response.status_code, trace), status=response.status_code)
            response["X-Request-ID"] = str(trace)
            add_never_cache_headers(response)
            return response
