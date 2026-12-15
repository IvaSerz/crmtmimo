from django.conf import settings
from django.db import models


class Outbox(models.Model):
    """The event envelope is fixed. Only dispatch state may change."""
    id = models.UUIDField(primary_key=True, editable=False)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    correlation = models.UUIDField(db_index=True)
    module = models.CharField(max_length=64)
    kind = models.CharField(max_length=96)
    version = models.PositiveIntegerField()
    subject_id = models.UUIDField()
    revision = models.PositiveBigIntegerField()
    occurred_at = models.DateTimeField()
    available_at = models.DateTimeField()
    dispatched_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=["dispatched_at", "available_at", "id"])]
        constraints = [
            models.CheckConstraint(condition=models.Q(version__gte=1, revision__gte=1),
                                   name="positive_event_versions"),
        ]
