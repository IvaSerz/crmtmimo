from functools import partial

from drf_spectacular.utils import extend_schema
from rest_framework import serializers as s
from rest_framework.response import Response

from modules.tasks import reviews, revisions, services
from .base import Resource, body, collection, page
from .contracts import Flag, Identifier, Search, Strict


class NewTask(Strict):
    team = s.UUIDField()
    title = s.CharField(max_length=180)
    expected_result = s.CharField(max_length=4000)
    assignees = s.ListField(child=s.UUIDField(), allow_empty=False)


class TaskInfo(NewTask):
    reviewer = s.UUIDField(allow_null=True)
    accepted = s.BooleanField()
    revision = s.IntegerField(min_value=0)
    id = s.UUIDField()
    team_name = s.CharField()
    author = s.UUIDField()
    created_at = s.DateTimeField()


class Tasks(Resource):
    @collection("tasks_list", TaskInfo, Search)
    def get(self, request, org):
        return page(request, TaskInfo, partial(services.listing, request.user, org), Search)

    @extend_schema(request=NewTask, responses={201: Identifier})
    def post(self, request, org):
        pk = services.create(request.user, org, **body(request, NewTask))
        return Response({"id": pk}, status=201)


class Task(Resource):
    @extend_schema(operation_id="tasks_detail", responses=TaskInfo)
    def get(self, request, org, task):
        return Response(TaskInfo(services.detail(request.user, org, task)).data)


class Submission(Strict):
    base_revision = s.IntegerField(min_value=0)
    evidence = s.UUIDField()
    result = s.CharField(max_length=4000)


class TaskRevision(Identifier):
    number = s.IntegerField(min_value=1)
    author = s.UUIDField()
    result = s.CharField()
    created_at = s.DateTimeField()
    evidence = s.UUIDField(allow_null=True)
    sha256 = s.CharField(allow_null=True)


class Revisions(Resource):
    @collection("task_revisions_list", TaskRevision)
    def get(self, request, org, task):
        return page(request, TaskRevision, partial(revisions.history, request.user, org, task))

    @extend_schema(operation_id="task_submit", request=Submission, responses={201: TaskRevision})
    def post(self, request, org, task):
        row = revisions.submit(request.user, org, task, **body(request, Submission))
        return Response(TaskRevision(row).data, status=201)


class ReviewerInput(Strict):
    reviewer = s.UUIDField()


class Reviewer(Resource):
    @extend_schema(operation_id="task_reviewer_assign", request=ReviewerInput, responses={204: None})
    def put(self, request, org, task):
        reviews.assign(request.user, org, task, **body(request, ReviewerInput))
        return Response(status=204)


class CheckInput(Strict):
    revision = s.IntegerField(min_value=1)
    passed = Flag()
    explanation = s.CharField(max_length=2000)


class ReviewInfo(CheckInput):
    id = s.UUIDField()
    reviewer = s.UUIDField()
    criterion = s.CharField()
    created_at = s.DateTimeField()


class Reviews(Resource):
    @collection("task_reviews_list", ReviewInfo)
    def get(self, request, org, task):
        return page(request, ReviewInfo, partial(reviews.history, request.user, org, task))

    @extend_schema(operation_id="task_check", request=CheckInput, responses={201: ReviewInfo})
    def post(self, request, org, task):
        row = reviews.check(request.user, org, task, **body(request, CheckInput))
        return Response(ReviewInfo(row).data, status=201)


class AcceptInput(Strict):
    revision = s.IntegerField(min_value=1)
    review = s.UUIDField()


class Acceptance(Resource):
    @extend_schema(operation_id="task_accept", request=AcceptInput, responses={201: Identifier})
    def post(self, request, org, task):
        pk = reviews.accept(request.user, org, task, **body(request, AcceptInput))
        return Response({"id": pk}, status=201)
