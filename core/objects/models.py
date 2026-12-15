from uuid import uuid4

from django.db import models


class Kind(models.TextChoices):
    PART_OF = "part_of", "Является частью"
    DEPENDS_ON = "depends_on", "Зависит от"
    BLOCKS = "blocks", "Блокирует"
    USES = "uses", "Использует"
    CONFIRMS = "confirms", "Подтверждает"
    REFUTES = "refutes", "Опровергает"
    CITES = "cites", "Цитирует"
    IMPLEMENTS = "implements", "Реализует"
    DOCUMENTS = "documents", "Документирует"
    CHECKS = "checks", "Проверяет"
    RESULT_OF = "result_of", "Является результатом"
    VERSION_OF = "version_of", "Является версией"
    DATA_SOURCE = "data_source", "Является источником данных"
    RELATED = "related", "Связан с"


class Record(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.PROTECT)
    team = models.ForeignKey("organizations.Team", on_delete=models.PROTECT)
    kind = models.CharField(max_length=80)
    local_id = models.UUIDField()
    revision = models.PositiveBigIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    archived_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "kind", "local_id"], name="object_identity"),
            models.CheckConstraint(condition=models.Q(revision__gt=0), name="object_revision"),
        ]
        indexes = [models.Index(fields=["organization", "kind", "archived_at"])]


class Edge(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    organization = models.ForeignKey("organizations.Organization", on_delete=models.PROTECT)
    source = models.ForeignKey(Record, related_name="outgoing", on_delete=models.PROTECT)
    target = models.ForeignKey(Record, related_name="incoming", on_delete=models.PROTECT)
    kind = models.CharField(max_length=24, choices=Kind.choices)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["organization", "source", "kind", "target"], name="unique_edge"),
            models.CheckConstraint(condition=~models.Q(source=models.F("target")), name="no_self_edge"),
            models.CheckConstraint(condition=models.Q(kind__in=Kind.values), name="known_edge_kind"),
        ]
        indexes = [models.Index(fields=["organization", "target", "kind"])]
