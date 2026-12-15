from uuid import uuid4

from django.conf import settings
from django.db import models


class Entity(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True


class Organization(Entity):
    name = models.CharField(max_length=160)
    archived_at = models.DateTimeField(null=True, blank=True)


class Membership(Entity):
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "organization"], name="one_membership")
        ]


class Team(Entity):
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT)
    name = models.CharField(max_length=120)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "name"], name="team_name_per_org")
        ]


class TeamMember(Entity):
    team = models.ForeignKey(Team, on_delete=models.CASCADE)
    member = models.ForeignKey(Membership, on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["team", "member"], name="unique_team_member")
        ]


class Role(Entity):
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT)
    team = models.ForeignKey(Team, null=True, on_delete=models.CASCADE)
    name = models.CharField(max_length=120)
    system = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "name"], name="unique_role_name")
        ]


class Rule(Entity):
    role = models.ForeignKey(Role, on_delete=models.CASCADE)
    action = models.CharField(max_length=64)
    allow = models.BooleanField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["role", "action"], name="unique_role_action")
        ]


class Assignment(Entity):
    member = models.ForeignKey(Membership, on_delete=models.CASCADE)
    role = models.ForeignKey(Role, on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["member", "role"], name="unique_member_role")
        ]


class AccessChange(Entity):
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=64)
    target_id = models.UUIDField()
    related_id = models.UUIDField(null=True)


class ModuleActivation(Entity):
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT)
    key = models.CharField(max_length=64)
    enabled = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "key"], name="one_module_per_org"),
            models.CheckConstraint(condition=~models.Q(key="core"), name="core_always_active"),
        ]


class ModuleTransition(models.Model):
    change = models.OneToOneField(AccessChange, primary_key=True, on_delete=models.PROTECT)
    ordinal = models.PositiveBigIntegerField(default=0)
    key = models.CharField(max_length=64)
    version = models.CharField(max_length=64)
    enabled = models.BooleanField()
