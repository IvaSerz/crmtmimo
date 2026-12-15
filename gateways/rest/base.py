from functools import lru_cache

from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema

from core.paging import Window
from core.permissions.policy import principal
from .contracts import PageQuery


class Resource(APIView):
    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if "org" in kwargs:
            principal(request.user, kwargs["org"])
        if request.method not in ("GET", "HEAD") and request.query_params:
            raise ValidationError("Unexpected query parameters")


def validated(serializer, data):
    if hasattr(data, "getlist") and any(len(data.getlist(k)) != 1 for k in data):
        raise ValidationError("Ambiguous input")
    form = serializer(data=data)
    form.is_valid(raise_exception=True)
    return dict(form.validated_data)


def body(request, serializer):
    return validated(serializer, request.data)


@lru_cache
def page_type(item):
    return type(item.__name__ + "Page", (serializers.Serializer,), {
        "count": serializers.IntegerField(min_value=0),
        "next": serializers.CharField(allow_null=True),
        "previous": serializers.CharField(allow_null=True),
        "results": item(many=True),
    })


def collection(operation, item, query=PageQuery):
    return extend_schema(operation_id=operation, parameters=[query], responses=page_type(item))


def page(request, item, fetch, query=PageQuery):
    params = validated(query, request.query_params)
    window = Window(offset=params.pop("offset"), limit=params.pop("limit"))
    results = fetch(window=window, **params)

    def link(offset):
        args = request.query_params.copy()
        args["limit"], args["offset"] = str(window.limit), str(offset)
        return f"{request.path}?{args.urlencode()}"

    following = window.offset + window.limit
    return Response({
        "count": window.count,
        "next": link(following) if following < window.count else None,
        "previous": link(max(0, window.offset - window.limit)) if window.offset else None,
        "results": item(results, many=True).data,
    })
