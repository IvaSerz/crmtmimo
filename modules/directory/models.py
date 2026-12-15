from django.db import models


class TeamProfile(models.Model):
    # The protected team is the single source of tenant identity.
    team = models.OneToOneField("organizations.Team", primary_key=True, on_delete=models.PROTECT)
    description = models.CharField(max_length=500)
    updated_at = models.DateTimeField(auto_now=True)
