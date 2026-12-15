from django.db import migrations
from core.guards_v1 import execute

from core.audit.canonical_v1 import GENESIS, checksum

TABLES = {
    "organizations_accesschange": "id",
    "organizations_moduletransition": "change_id",
    "audit_seal": "change_id",
}


def install(apps, editor):
    if editor.connection.vendor not in ("sqlite", "postgresql"):
        raise NotImplementedError("Install append-only guards for this database first")
    db = editor.connection.alias
    changes = apps.get_model("organizations", "AccessChange").objects.using(db)
    events = apps.get_model("events", "Outbox").objects.using(db)
    seals = apps.get_model("audit", "Seal").objects.using(db)
    last_org = None
    for change in changes.order_by("organization_id", "created_at", "pk").iterator():
        org = change.organization_id
        if last_org != org:
            last_org, position, previous = org, 0, GENESIS
        position += 1
        correlation = events.filter(pk=change.pk, organization_id=org).values_list(
            "correlation", flat=True,
        ).first()
        legacy = correlation is None
        correlation = correlation or change.pk
        digest = checksum(change, position, previous, correlation, legacy)
        seals.create(change_id=change.pk, organization_id=org, position=position,
                     previous=previous, digest=digest, correlation=correlation, legacy=legacy)
        previous = digest

    for table, pk in TABLES.items():
        for op in ("UPDATE", "DELETE"):
            execute(editor, f"""
                CREATE TRIGGER protect_{table}_{op} BEFORE {op} ON {table}
                BEGIN SELECT RAISE(ABORT, 'append only'); END
            """)
        execute(editor, f"""
            CREATE TRIGGER protect_{table}_INSERT BEFORE INSERT ON {table}
            WHEN EXISTS (SELECT 1 FROM {table} WHERE {pk}=NEW.{pk})
            BEGIN SELECT RAISE(ABORT, 'append only'); END
        """)
    execute(editor, """
        CREATE TRIGGER seal_scope BEFORE INSERT ON audit_seal
        WHEN NOT EXISTS (SELECT 1 FROM organizations_accesschange
                         WHERE id=NEW.change_id AND organization_id=NEW.organization_id)
          OR NEW.position<>1+COALESCE((SELECT MAX(position) FROM audit_seal
                                       WHERE organization_id=NEW.organization_id),0)
          OR NEW.previous<>COALESCE((SELECT digest FROM audit_seal
              WHERE organization_id=NEW.organization_id ORDER BY position DESC LIMIT 1),hex(zeroblob(32)))
        BEGIN SELECT RAISE(ABORT, 'invalid audit chain'); END
    """)


def remove(apps, editor):
    execute(editor, "DROP TRIGGER seal_scope")
    for table in TABLES:
        for op in ("UPDATE", "DELETE", "INSERT"):
            execute(editor, f"DROP TRIGGER protect_{table}_{op}")
    apps.get_model("audit", "Seal").objects.using(editor.connection.alias).all().delete()


class Migration(migrations.Migration):
    dependencies = [("audit", "0001_initial"), ("events", "0002_fixed_envelope")]
    operations = [migrations.RunPython(install, remove)]
