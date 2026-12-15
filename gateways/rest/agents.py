from django.core.exceptions import PermissionDenied
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from drf_spectacular.utils import extend_schema
from rest_framework import serializers as s
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed, ValidationError
from rest_framework.response import Response

from delegations import services
from .base import Resource, body
from .contracts import Strict


class Scopes(s.Serializer):
    scopes = s.ListField(child=s.ChoiceField(choices=services.SCOPES))


class RequestGrant(Strict):
    scopes = s.ListField(child=s.ChoiceField(choices=services.SCOPES), min_length=1, max_length=2)
    task_ids = s.ListField(child=s.UUIDField(), min_length=1, max_length=25)


class ActiveGrant(Scopes):
    id = s.UUIDField()
    expires_at = s.DateTimeField()
    remaining = s.IntegerField()
    tasks = s.ListField(child=s.UUIDField())


class IssuedGrant(Scopes):
    id = s.UUIDField()
    expires_at = s.DateTimeField()
    remaining = s.IntegerField()
    token = s.CharField()


class Grants(Resource):
    @extend_schema(operation_id="agent_grants_list", responses=ActiveGrant(many=True))
    def get(self, request, org):
        return Response(ActiveGrant(services.active(request.user, org), many=True).data)

    @extend_schema(operation_id="agent_issue", request=RequestGrant, responses={201: IssuedGrant})
    def post(self, request, org):
        grant = services.issue(request.user, org, **body(request, RequestGrant))
        return Response(IssuedGrant(grant).data, status=201)


class Revoke(Resource):
    @extend_schema(operation_id="agent_revoke", responses={204: None})
    def delete(self, request, org, grant_id):
        services.revoke(request.user, org, grant_id)
        return Response(status=204)


class RevokeScope(Resource):
    @extend_schema(operation_id="agent_revoke_scope", responses={204: None})
    def delete(self, request, org, grant_id, scope):
        services.revoke(request.user, org, grant_id, scope)
        return Response(status=204)


class Delegated(BaseAuthentication):
    def authenticate_header(self, request):
        return "Bearer"

    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if len(parts) != 2 or parts[0].lower() != b"bearer":
            raise AuthenticationFailed()
        try:
            token = parts[1].decode("ascii")
            actor, _ = services.authenticate(token)
        except (UnicodeError, PermissionDenied):
            raise AuthenticationFailed() from None
        return actor, token


class DelegatedScheme(OpenApiAuthenticationExtension):
    target_class = Delegated
    name = "agentBearer"

    def get_security_definition(self, auto_schema):
        return {"type": "http", "scheme": "bearer"}


class AgentRead(Resource):
    authentication_classes = [Delegated]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if request.query_params:
            raise ValidationError("Unexpected query parameters")


class AgentScopes(AgentRead):
    @extend_schema(operation_id="agent_scopes", responses=Scopes)
    def get(self, request):
        return Response(services.read(request.auth))


class AgentSummary(s.Serializer):
    id = s.UUIDField()
    title = s.CharField()
    accepted = s.BooleanField()
    revision = s.IntegerField()


class AgentDetail(AgentSummary):
    expected_result = s.CharField()


class AgentList(s.Serializer):
    tasks = AgentSummary(many=True)


class AgentTasks(AgentRead):
    @extend_schema(operation_id="agent_tasks_list", responses=AgentList)
    def get(self, request):
        return Response(AgentList(services.read(request.auth, "tasks.list")).data)


class AgentTask(AgentRead):
    @extend_schema(operation_id="agent_tasks_get", responses=AgentDetail)
    def get(self, request, task):
        return Response(AgentDetail(services.read(request.auth, "tasks.get", task)).data)
