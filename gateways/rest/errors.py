import logging

from django.core import exceptions as django
from django.db import IntegrityError
from django.http import Http404
from rest_framework import exceptions as drf
from rest_framework.response import Response
from rest_framework.views import exception_handler, set_rollback

from core.storage.crypto import KeyUnavailable

ERRORS = {
    400: ("invalid_input", "Проверьте параметры запроса."),
    401: ("authentication_required", "Войдите в систему."),
    403: ("forbidden", "Запрос отклонён."),
    404: ("not_found", "Ресурс не найден."),
    405: ("method_not_allowed", "Метод не поддерживается."),
    406: ("not_acceptable", "Формат ответа не поддерживается."),
    409: ("conflict", "Операция конфликтует с текущим состоянием."),
    413: ("too_large", "Превышен размер запроса."),
    415: ("unsupported_media_type", "Формат запроса не поддерживается."),
    429: ("rate_limited", "Слишком много запросов."),
    500: ("internal_error", "Внутренняя ошибка."),
    503: ("unavailable", "Сервис временно недоступен."),
}


def payload(status, trace, code=None, fields=None):
    key, message = ERRORS.get(status, ERRORS[500])
    return {"error": {"code": code or key, "message": message,
                      "fields": fields or {}, "request_id": str(trace)}}


def handle(exc, context):
    request = context["request"]
    code = None
    fields = {}
    if isinstance(exc, (django.PermissionDenied, Http404)):
        response = Response(status=404)
    elif isinstance(exc, django.ValidationError):
        conflict = getattr(exc, "code", None) in ("cycle", "stale_revision", "invalid_module_graph")
        response = Response(status=409 if conflict else 400)
        if conflict:
            code = exc.code
    elif isinstance(exc, IntegrityError) and (
        "UNIQUE constraint failed" in str(exc) or getattr(exc.__cause__, "sqlstate", None) == "23505"
    ):
        response = Response(status=409)
    elif isinstance(exc, KeyUnavailable):
        response = Response(status=503)
    elif isinstance(exc, django.RequestDataTooBig):
        response = Response(status=413)
    else:
        response = exception_handler(exc, context)
        if response is None:
            set_rollback()
            logging.getLogger(__name__).error("API error %s (%s)", request.api_trace, type(exc).__name__)
            response = Response(status=500)
        if isinstance(exc, drf.ValidationError) and isinstance(exc.detail, dict):
            for name, errors in exc.detail.items():
                fields[name] = [getattr(item, "code", "invalid") for item in errors] if isinstance(
                    errors, list
                ) else ["invalid"]
    response.data = payload(response.status_code, request.api_trace, code, fields)
    return response
