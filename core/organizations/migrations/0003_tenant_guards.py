"""SQLite equivalent of tenant FK checks. Fail closed on untested backends."""
from django.db import migrations
from core.guards_v1 import execute


def guards():
    for table, left, right in (
        ("teammember", "team", "membership"),
        ("assignment", "role", "membership"),
        ("role", "team", None),
    ):
        tenant = f"(SELECT organization_id FROM organizations_{left} WHERE id=NEW.{left}_id)"
        other = ("(SELECT organization_id FROM organizations_membership WHERE id=NEW.member_id)"
                 if right else "NEW.organization_id")
        condition = f"NEW.{left}_id IS NOT NULL AND {tenant} IS NOT {other}"
        for event in ("INSERT", "UPDATE"):
            yield f"guard_{table}_{event}", table, event, condition
    for table in ("team", "membership", "role"):
        yield f"fixed_{table}", table, "UPDATE", "NEW.organization_id IS NOT OLD.organization_id"


def install(apps, schema_editor):
    if schema_editor.connection.vendor not in ("sqlite", "postgresql"):
        raise NotImplementedError("Implement and test tenant constraints for this backend first")
    for name, table, event, condition in guards():
        execute(schema_editor, f"""
            CREATE TRIGGER {name} BEFORE {event} ON organizations_{table}
            WHEN {condition}
            BEGIN SELECT RAISE(ABORT, 'invalid tenant reference'); END
        """)


def uninstall(apps, schema_editor):
    for name, *_ in guards():
        execute(schema_editor, f"DROP TRIGGER {name}")


class Migration(migrations.Migration):
    dependencies = [("organizations", "0002_access")]
    operations = [migrations.RunPython(install, uninstall)]
