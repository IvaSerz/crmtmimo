from functools import partial
from django.http import HttpResponse

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.renderers import JSONRenderer

from core.audit.services import history
from core.contracts import Reference
from core.objects import services as graph
from core.storage import services as storage
from core.storage.views import attachment
from modules.directory import services as directory
from modules.directory_export.services import export_json

from . import contracts as dto
from .base import Resource, body, collection, page


class Objects(Resource):
    @collection("objects_list", dto.ObjectInfo, dto.ObjectQuery)
    def get(self, request, org):
        return page(request, dto.ObjectInfo, partial(graph.objects, request.user, org), dto.ObjectQuery)

    @extend_schema(request=dto.Register, responses=dto.ObjectInfo)
    def post(self, request, org):
        item = graph.register(request.user, org, **body(request, dto.Register))
        return Response(dto.ObjectInfo(item).data)


class Object(Resource):
    @extend_schema(responses=dto.ObjectInfo)
    def get(self, request, org, obj):
        return Response(dto.ObjectInfo(graph.get_object(request.user, org, obj)).data)


class Archive(Resource):
    @extend_schema(request=dto.Revision, responses=dto.ObjectInfo)
    def post(self, request, org, obj):
        ref = Reference(obj, **body(request, dto.Revision))
        return Response(dto.ObjectInfo(graph.archive(request.user, org, ref)).data)


class Restore(Resource):
    @extend_schema(request=dto.Revision, responses=dto.ObjectInfo)
    def post(self, request, org, obj):
        ref = Reference(obj, **body(request, dto.Revision))
        return Response(dto.ObjectInfo(graph.restore(request.user, org, ref)).data)


class Archived(Resource):
    @collection("team_archive_list", dto.ObjectInfo)
    def get(self, request, org, team):
        return page(request, dto.ObjectInfo, partial(graph.archived, request.user, org, team))


class Links(Resource):
    @collection("object_links_list", dto.Link, dto.LinkQuery)
    def get(self, request, org, obj):
        return page(request, dto.Link, partial(graph.links, request.user, org, obj), dto.LinkQuery)

    @extend_schema(request=dto.NewLink, responses=dto.Link)
    def post(self, request, org, obj):
        edge = graph.connect(request.user, org, obj, **body(request, dto.NewLink))
        return Response(dto.Link(edge).data)


class Link(Resource):
    @extend_schema(responses={204: None})
    def delete(self, request, org, edge):
        graph.disconnect(request.user, org, edge)
        return Response(status=204)


class Audit(Resource):
    @collection("audit_list", dto.AuditEntry, dto.AuditQuery)
    def get(self, request, org):
        return page(request, dto.AuditEntry, partial(history, request.user, org), dto.AuditQuery)


class Files(Resource):
    parser_classes = [MultiPartParser]

    @collection("team_files_list", dto.FileInfo, dto.Search)
    def get(self, request, org, team):
        fetch = partial(storage.listing, request.user, org, team)
        return page(request, dto.FileInfo, fetch, dto.Search)

    @extend_schema(request=dto.Upload, responses={202: dto.FileInfo})
    def post(self, request, org, team):
        file = body(request, dto.Upload)["file"]
        return Response(dto.FileInfo(storage.upload(request.user, org, team, file)).data, status=202)


class AttachmentRenderer(JSONRenderer):
    # The binary success response bypasses DRF rendering. Errors stay JSON.
    media_type = "application/octet-stream"
    format = "bin"


class Download(Resource):
    renderer_classes = [JSONRenderer, AttachmentRenderer]

    def finalize_response(self, request, response, *args, **kwargs):
        if isinstance(response, Response):
            request.accepted_renderer = JSONRenderer()
            request.accepted_media_type = "application/json"
        return super().finalize_response(request, response, *args, **kwargs)

    @extend_schema(responses={(200, "application/octet-stream"): OpenApiTypes.BINARY})
    def get(self, request, org, team, file_id):
        return attachment(*storage.download(request.user, org, team, file_id))


class Directory(Resource):
    @collection("directory_list", dto.Entry, dto.Search)
    def get(self, request, org):
        return page(request, dto.Entry, partial(directory.entries, request.user, org), dto.Search)


class Profile(Resource):
    @extend_schema(request=dto.Profile, responses={204: None})
    def put(self, request, org, team):
        directory.describe(request.user, org, team, **body(request, dto.Profile))
        return Response(status=204)


class DirectoryExport(Resource):
    @extend_schema(operation_id="directory_export", responses=dto.Entry(many=True))
    def get(self, request, org):
        return HttpResponse(export_json(request.user, org), content_type="application/json",
                            headers={"Content-Disposition": 'attachment; filename="directory.json"'})
