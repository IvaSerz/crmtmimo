from django.db import models


class Seal(models.Model):
    change = models.OneToOneField("organizations.AccessChange", primary_key=True, on_delete=models.PROTECT)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.PROTECT)
    position = models.PositiveBigIntegerField()
    correlation = models.UUIDField()
    previous = models.CharField(max_length=64)
    digest = models.CharField(max_length=64)
    legacy = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "position"], name="audit_sequence"),
        ]
        indexes = [models.Index(fields=["organization", "correlation"])]
