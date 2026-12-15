from uuid import uuid4

from django.conf import settings
from django.db import models


class State(models.TextChoices):
    QUARANTINE = "quarantine"
    READY = "ready"
    REJECTED = "rejected"
    DAMAGED = "damaged"


class Blob(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.PROTECT)
    team = models.ForeignKey("organizations.Team", on_delete=models.PROTECT)
    uploader = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    name = models.CharField(max_length=150)
    size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    key_id = models.CharField(max_length=32)
    ciphertext = models.BinaryField()
    state = models.CharField(max_length=16, choices=State.choices, default=State.QUARANTINE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["organization", "team", "state", "created_at"])]
        constraints = [
            models.CheckConstraint(condition=models.Q(size__gt=0), name="blob_nonempty"),
            models.CheckConstraint(condition=models.Q(state__in=State.values), name="blob_state"),
        ]
