from uuid import uuid4

from django.db import models


class Grant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    login = models.ForeignKey("identity.LoginSession", on_delete=models.CASCADE)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.CASCADE)
    digest = models.CharField(max_length=64, unique=True)
    scopes = models.JSONField()
    tasks = models.JSONField()
    expires_at = models.DateTimeField()
    remaining = models.PositiveIntegerField(default=60)
