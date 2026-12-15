from django.conf import settings
from django.http import JsonResponse


class BodyLimit:
    """Reject oversized multipart requests before CSRF triggers multipart parsing."""
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.content_type == "multipart/form-data":
            try:
                size = int(request.META.get("CONTENT_LENGTH") or "0")
            except ValueError:
                size = 0
            if not 0 < size <= settings.STORAGE_MAX_BYTES + 65536:
                return JsonResponse({"error": "invalid_size"}, status=413)
        return self.get_response(request)
