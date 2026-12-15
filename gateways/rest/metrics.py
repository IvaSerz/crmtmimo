from dataclasses import asdict

from django.utils.dateparse import parse_datetime
from django.utils.timezone import is_aware
from drf_spectacular.utils import extend_schema
from rest_framework import serializers as s
from rest_framework.response import Response

from core.contracts import Context
from modules.tasks.metrics import Acceptances, AcceptedCount
from .base import Resource, validated
from .contracts import Strict


class Instant(s.DateTimeField):
    def to_internal_value(self, value):
        try:
            parsed = parse_datetime(value)
            if parsed is not None and is_aware(parsed):
                return self.enforce_timezone(parsed)
        except (ValueError, OverflowError):
            pass
        raise s.ValidationError("Укажите дату и время с часовым поясом.")


class Period(Strict):
    start = Instant()
    end = Instant()


class Projection(Strict):
    start = Instant(required=False)
    end = Instant(required=False)
    fields = s.CharField(max_length=128, default=",".join(Acceptances.fields))
    limit = s.IntegerField(default=25, min_value=1, max_value=100)
    cursor = s.CharField(max_length=2048, required=False)


class SourceRef(s.Serializer):
    object_id = s.UUIDField()
    revision = s.IntegerField()


class DecisionFields(s.Serializer):
    title = s.CharField(required=False)
    team_id = s.UUIDField(required=False)
    accepted_at = s.DateTimeField(required=False)


class DecisionRow(s.Serializer):
    reference = SourceRef()
    values = DecisionFields()


class DecisionPage(s.Serializer):
    source = s.CharField()
    version = s.CharField()
    fields = s.DictField(child=s.CharField())
    snapshot = s.UUIDField()
    rows = DecisionRow(many=True)
    next_cursor = s.CharField(allow_null=True)


class MetricResult(Period):
    metric = s.CharField()
    value = s.IntegerField()
    unit = s.CharField()
    formula_version = s.CharField()
    sources = SourceRef(many=True)
    complete = s.BooleanField()


class Decisions(Resource):
    @extend_schema(operation_id="task_acceptances_read", parameters=[Projection], responses=DecisionPage)
    def get(self, request, org):
        params = validated(Projection, request.query_params)
        fields = tuple(params.pop("fields").split(","))
        cursor = params.pop("cursor", None)
        source = Acceptances(request.user, **params)
        page = source.read(Context(org, request.user.pk, request.api_trace), fields, cursor)
        return Response(DecisionPage({
            "source": source.key, "version": source.version, "fields": dict(source.fields),
            "snapshot": page.snapshot, "next_cursor": page.next_cursor,
            "rows": [{"reference": ref, "values": values} for ref, values in page.rows],
        }).data)


class Count(Resource):
    @extend_schema(operation_id="task_accepted_count", parameters=[Period], responses=MetricResult)
    def get(self, request, org):
        period = validated(Period, request.query_params)
        metric = AcceptedCount(request.user)
        value = metric.compute(Context(org, request.user.pk, request.api_trace), **period)
        return Response(MetricResult({"metric": metric.key, **period, **asdict(value)}).data)
