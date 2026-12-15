from uuid import uuid4

from django.db import models


class Task(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    team = models.ForeignKey("organizations.Team", on_delete=models.PROTECT)
    author = models.ForeignKey("organizations.Membership", on_delete=models.PROTECT)
    title = models.CharField(max_length=180)
    expected_result = models.TextField(max_length=4000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=~models.Q(title="") & ~models.Q(expected_result=""),
                                   name="task_requires_result"),
        ]


class Assignee(models.Model):
    task = models.ForeignKey(Task, related_name="assignments", on_delete=models.CASCADE)
    member = models.ForeignKey("organizations.Membership", on_delete=models.PROTECT)
    # A new team membership must not silently restore an old grant.
    seat = models.ForeignKey("organizations.TeamMember", null=True, on_delete=models.SET_NULL)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["task", "member"], name="task_member_once"),
        ]


class Revision(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    task = models.ForeignKey(Task, related_name="revisions", on_delete=models.PROTECT)
    number = models.PositiveIntegerField()
    assignment = models.ForeignKey(Assignee, on_delete=models.PROTECT)
    result = models.TextField(max_length=4000)
    evidence = models.ForeignKey("storage.Blob", on_delete=models.PROTECT)
    sha256 = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["task", "number"], name="task_revision_once"),
            models.CheckConstraint(condition=models.Q(number__gt=0) & ~models.Q(result=""),
                                   name="task_revision_result"),
        ]


class Reviewer(models.Model):
    task = models.OneToOneField(Task, primary_key=True, on_delete=models.PROTECT)
    seat = models.ForeignKey("organizations.TeamMember", null=True, on_delete=models.SET_NULL)
    grant = models.UUIDField(default=uuid4)


class Review(models.Model):
    id = models.UUIDField(default=uuid4, primary_key=True, editable=False)
    revision = models.ForeignKey(Revision, on_delete=models.PROTECT)
    reviewer = models.ForeignKey("organizations.Membership", on_delete=models.PROTECT)
    grant = models.UUIDField()
    criterion = models.TextField()
    passed = models.BooleanField()
    explanation = models.TextField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)
    sequence = models.PositiveIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["revision", "sequence"], name="task_review_sequence"),
        ]


class Acceptance(models.Model):
    task = models.OneToOneField(Task, primary_key=True, on_delete=models.PROTECT)
    review = models.OneToOneField(Review, on_delete=models.PROTECT)
    change = models.OneToOneField("organizations.AccessChange", on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
