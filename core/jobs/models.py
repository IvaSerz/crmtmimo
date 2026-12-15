from uuid import uuid4

from django.db import models


class State(models.TextChoices):
    READY = "ready"
    LEASED = "leased"
    DONE = "done"
    DEAD = "dead"


class Job(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    event = models.ForeignKey("events.Outbox", on_delete=models.PROTECT)
    consumer = models.CharField(max_length=96)
    module = models.CharField(max_length=64)
    state = models.CharField(max_length=12, choices=State.choices, default=State.READY)
    available_at = models.DateTimeField()
    attempts = models.PositiveIntegerField(default=0)
    lease_token = models.UUIDField(null=True)
    lease_until = models.DateTimeField(null=True)
    error_code = models.CharField(max_length=40, blank=True)
    requeues = models.PositiveIntegerField(default=0)

    class Meta:
        indexes = [
            models.Index(fields=["state", "available_at"]),
            models.Index(fields=["state", "lease_until"]),
        ]
        constraints = [
            models.UniqueConstraint(fields=["event", "consumer"], name="job_per_event_consumer"),
            models.CheckConstraint(condition=(
                models.Q(state="leased", lease_token__isnull=False, lease_until__isnull=False)
                | models.Q(state__in=["ready", "done", "dead"],
                           lease_token__isnull=True, lease_until__isnull=True)
            ), name="job_lease_consistency"),
        ]


class Receipt(models.Model):
    job = models.OneToOneField(Job, primary_key=True, on_delete=models.PROTECT)
    completed_at = models.DateTimeField(auto_now_add=True)


class EventCount(models.Model):
    """Internal delivery projection. Never used as a user-visible activity score."""
    organization = models.ForeignKey("organizations.Organization", on_delete=models.PROTECT)
    kind = models.CharField(max_length=96)
    count = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "kind"], name="count_per_event_kind"),
        ]
