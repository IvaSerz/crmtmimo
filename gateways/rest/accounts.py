from django.contrib.auth import logout
from django.core.exceptions import PermissionDenied as Denied
from django.middleware.csrf import get_token
from django.views.decorators.debug import sensitive_post_parameters
from django.utils.decorators import method_decorator
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import PermissionDenied, Throttled
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from core.accounts import authentication as auth, tickets
from core.accounts.security import within_limits
from . import contracts as dto
from .base import Resource, body, collection, page


def check_limit(request, action, subject):
    if not within_limits(request, action, subject):
        raise Throttled()


@method_decorator(sensitive_post_parameters(), name="dispatch")
class Public(Resource):
    public_form = True
    permission_classes = [AllowAny]

    def handle_exception(self, exc):
        if isinstance(exc, Denied):
            exc = PermissionDenied()
        return super().handle_exception(exc)


class Index(Public):
    @extend_schema(operation_id="api_index", responses=dto.Index)
    def get(self, request):
        return Response({
            "version": request.version,
            "session": request.path + "session/",
            "organizations": request.path + "organizations/",
            "schema": request.path + "schema/",
        })


class Session(Public):
    @extend_schema(responses=dto.SessionInfo)
    def get(self, request):
        return Response({"csrf": get_token(request._request),
                         "authenticated": request.user.is_authenticated,
                         "user_id": request.user.pk})


class Login(Public):
    @extend_schema(request=dto.Login, responses=dto.Step)
    def post(self, request):
        data = body(request, dto.Login)
        data["email"] = data["email"].lower()
        check_limit(request, "login", data["email"])
        return Response(auth.begin(request._request, **data))


class Setup(Public):
    @extend_schema(request=dto.Token, responses=dto.Step)
    def post(self, request):
        check_limit(request, "setup", request.session.get("pending"))
        return Response(auth.setup(request._request, **body(request, dto.Token)))


class Verify(Public):
    @extend_schema(request=dto.Factor, responses=dto.Step)
    def post(self, request):
        check_limit(request, "verify", request.session.get("pending"))
        return Response(auth.verify(request._request, **body(request, dto.Factor)))


class Reset(Public):
    @extend_schema(request=dto.Email, responses={202: dto.Accepted})
    def post(self, request):
        email = body(request, dto.Email)["email"].lower()
        check_limit(request, "reset", email)
        return Response(tickets.request_reset(email), status=202)


class Confirm(Public):
    @extend_schema(request=dto.ConfirmReset, responses={204: None})
    def post(self, request):
        data = body(request, dto.ConfirmReset)
        check_limit(request, "reset-confirm", data["token"])
        tickets.reset(**data)
        return Response(status=204)


class Accept(Public):
    @extend_schema(request=dto.AcceptInvite, responses={204: None})
    def post(self, request):
        data = body(request, dto.AcceptInvite)
        check_limit(request, "accept", data["token"])
        tickets.accept(request.user, **data)
        return Response(status=204)


class Logout(Resource):
    @extend_schema(request=None, responses={204: None})
    def post(self, request):
        logout(request._request)
        return Response(status=204)


class Codes(Resource):
    @extend_schema(request=dto.Password, responses=dto.Codes)
    def post(self, request):
        check_limit(request, "codes", request.user.pk)
        return Response(auth.replace_codes(request.user, **body(request, dto.Password)))


class Sessions(Resource):
    @collection("sessions_list", dto.ActiveSession)
    def get(self, request):
        return page(request, dto.ActiveSession,
                    lambda window: auth.sessions(request._request, window=window)["sessions"])


class Revoke(Resource):
    @extend_schema(responses={204: None})
    def delete(self, request, session_id):
        check_limit(request, "revoke", request.user.pk)
        auth.revoke(request._request, session_id)
        return Response(status=204)
