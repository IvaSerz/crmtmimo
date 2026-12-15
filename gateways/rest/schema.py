from drf_spectacular.authentication import SessionScheme
from .errors import ERRORS


class ApiSessionScheme(SessionScheme):
    target_class = "gateways.rest.auth.Session"
    priority = 1


def responses(result, generator, request, public):
    """Describe the shared error envelope on every operation."""
    schemas = result.setdefault("components", {}).setdefault("schemas", {})
    schemas["ApiError"] = {
        "type": "object", "required": ["error"],
        "properties": {"error": {
            "type": "object", "required": ["code", "message", "fields", "request_id"],
            "properties": {
                "code": {"type": "string"}, "message": {"type": "string"},
                "request_id": {"type": "string", "format": "uuid"},
                "fields": {"type": "object", "additionalProperties": {
                    "type": "array", "items": {"type": "string"},
                }},
            },
        }},
    }
    shared = result["components"].setdefault("responses", {})
    for status, (key, message) in ERRORS.items():
        shared[key] = {"description": message, "content": {
            "application/json": {"schema": {"$ref": "#/components/schemas/ApiError"}},
        }}
    for path in result["paths"].values():
        for method, operation in path.items():
            if "responses" not in operation:
                continue
            codes = [400, 401, 403, 404, 405, 406, 429, 500, 503]
            if method not in ("get", "head"):
                codes += [409, 413, 415]
                operation.setdefault("parameters", []).append({
                    "name": "X-CSRFToken", "in": "header", "required": True,
                    "schema": {"type": "string"},
                })
            for status in codes:
                operation["responses"][str(status)] = {"$ref": "#/components/responses/" + ERRORS[status][0]}
    return result
