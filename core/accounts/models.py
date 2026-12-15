from uuid import uuid4

from django.conf import settings
from django.db import models


class Device(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, primary_key=True, on_delete=models.CASCADE)
    ciphertext = models.BinaryField()
    last_step = models.BigIntegerField()


class BackupCode(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    digest = models.CharField(max_length=64, unique=True)


class Ticket(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    digest = models.CharField(max_length=64, unique=True)
    email = models.EmailField()
    expires = models.DateTimeField(db_index=True)
    # Reset tickets have a user. Invitations have an organization and issuer.
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.CASCADE)
    organization = models.ForeignKey("organizations.Organization", null=True, on_delete=models.CASCADE)
    issuer = models.ForeignKey("organizations.Membership", null=True, on_delete=models.CASCADE)


class RateBucket(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    count = models.PositiveIntegerField(default=0)
    expires = models.DateTimeField(db_index=True)
