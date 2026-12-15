from dataclasses import asdict
from functools import partial

from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import Throttled
from rest_framework.response import Response

from core import activations
from core.accounts import tickets
from core.accounts.security import within_limits
from core.organizations import commands as cmd, services

from . import contracts as dto
from .base import Resource, body, collection, page


class Organizations(Resource):
    @collection("organizations_list", dto.Named, dto.Search)
    def get(self, request):
        return page(request, dto.Named, partial(services.workspaces, request.user), dto.Search)

    @extend_schema(request=dto.NewOrganization, responses={201: dto.Identifier})
    def post(self, request):
        pk = cmd.create_organization(request.user, **body(request, dto.NewOrganization))
        return Response({"id": pk}, status=201)


class Organization(Resource):
    @extend_schema(responses=dto.Named)
    def get(self, request, org):
        return Response(dto.Named(services.workspace(request.user, org)).data)


class Team(Resource):
    @extend_schema(responses=dto.Named)
    def get(self, request, org, team):
        return Response(dto.Named(services.team_info(request.user, org, team)).data)


class Teams(Resource):
    @collection("teams_list", dto.Named, dto.Search)
    def get(self, request, org):
        return page(request, dto.Named, partial(services.teams, request.user, org), dto.Search)

    @extend_schema(request=dto.NewTeam, responses={201: dto.Identifier})
    def post(self, request, org):
        pk = cmd.create_team(request.user, org, **body(request, dto.NewTeam))
        return Response({"id": pk}, status=201)


class Members(Resource):
    @collection("members_list", dto.Member, dto.Search)
    def get(self, request, org):
        return page(request, dto.Member, partial(services.members, request.user, org), dto.Search)


class Invitations(Resource):
    @extend_schema(request=dto.Email, responses={202: dto.Accepted})
    def post(self, request, org):
        if not within_limits(request, "invite", request.user.pk):
            raise Throttled()
        email = body(request, dto.Email)["email"].lower()
        return Response(tickets.invite(request.user, org, email), status=202)


class Member(Resource):
    @extend_schema(responses={204: None})
    def delete(self, request, org, member):
        cmd.remove_member(request.user, org, member)
        return Response(status=204)


class TeamMembers(Resource):
    @collection("team_members_list", dto.Member, dto.Search)
    def get(self, request, org, team):
        fetch = partial(services.members, request.user, org, team=team)
        return page(request, dto.Member, fetch, dto.Search)


class TeamMembership(Resource):
    @extend_schema(request=None, responses={204: None})
    def put(self, request, org, team, member):
        cmd.set_team_member(request.user, org, team, member, present=True)
        return Response(status=204)

    @extend_schema(responses={204: None})
    def delete(self, request, org, team, member):
        cmd.set_team_member(request.user, org, team, member, present=False)
        return Response(status=204)


class Roles(Resource):
    @collection("roles_list", dto.Role, dto.Search)
    def get(self, request, org):
        def fetch(**params):
            return [{**asdict(row), "rules": dict(row.rules)}
                    for row in services.roles(request.user, org, **params)]
        return page(request, dto.Role, fetch, dto.Search)

    @extend_schema(request=dto.NewRole, responses={201: dto.Identifier})
    def post(self, request, org):
        pk = cmd.create_role(request.user, org, **body(request, dto.NewRole))
        return Response({"id": pk}, status=201)


class Role(Resource):
    @extend_schema(request=dto.RoleUpdate, responses={204: None})
    def put(self, request, org, role):
        cmd.update_role(request.user, org, role, **body(request, dto.RoleUpdate))
        return Response(status=204)

    @extend_schema(responses={204: None})
    def delete(self, request, org, role):
        cmd.delete_role(request.user, org, role)
        return Response(status=204)


class Assignment(Resource):
    @extend_schema(request=None, responses={204: None})
    def put(self, request, org, role, member):
        cmd.set_role(request.user, org, role, member, assigned=True)
        return Response(status=204)

    @extend_schema(responses={204: None})
    def delete(self, request, org, role, member):
        cmd.set_role(request.user, org, role, member, assigned=False)
        return Response(status=204)


class Modules(Resource):
    @collection("modules_list", dto.Module, dto.ModuleQuery)
    def get(self, request, org):
        def fetch(window, enabled=None):
            rows = activations.configuration(request.user, org)
            if enabled is not None:
                rows = [row for row in rows if row.enabled == (enabled == "true")]
            return window.select(rows)
        return page(request, dto.Module, fetch, dto.ModuleQuery)


class Module(Resource):
    @extend_schema(request=dto.Switch, responses={204: None})
    def put(self, request, org, key):
        activations.set_enabled(request.user, org, key, **body(request, dto.Switch))
        return Response(status=204)


class Transitions(Resource):
    @collection("module_history_list", dto.Transition)
    def get(self, request, org):
        return page(request, dto.Transition, partial(activations.history, request.user, org))
