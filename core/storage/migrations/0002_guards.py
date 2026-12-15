from django.db import migrations
from core.guards_v1 import execute

ACTIONS = ("files.read", "files.upload", "audit.read")


def install(apps, editor):
    db = editor.connection.alias
    roles = apps.get_model("organizations", "Role").objects.using(db)
    rules = apps.get_model("organizations", "Rule").objects.using(db)
    for role in roles.filter(system=True, team=None).iterator():
        for action in ACTIONS:
            rules.get_or_create(role=role, action=action, defaults={"allow": True})
    execute(editor, """
        CREATE TRIGGER blob_scope BEFORE INSERT ON storage_blob
        WHEN NEW.state<>'quarantine'
          OR EXISTS (SELECT 1 FROM storage_blob WHERE id=NEW.id)
          OR NOT EXISTS (SELECT 1 FROM organizations_team
                         WHERE id=NEW.team_id AND organization_id=NEW.organization_id)
          OR NOT EXISTS (SELECT 1 FROM organizations_membership
                         WHERE user_id=NEW.uploader_id AND organization_id=NEW.organization_id
                         AND active=1)
        BEGIN SELECT RAISE(ABORT, 'invalid file scope'); END
    """)
    execute(editor, """
        CREATE TRIGGER blob_identity BEFORE UPDATE OF id, organization_id, team_id,
            uploader_id, name, size, sha256, key_id, created_at ON storage_blob
        BEGIN SELECT RAISE(ABORT, 'immutable file metadata'); END
    """)
    execute(editor, """
        CREATE TRIGGER blob_clearance BEFORE UPDATE OF state ON storage_blob
        WHEN NEW.state='ready' AND NOT EXISTS (
            SELECT 1 FROM organizations_accesschange AS c
            JOIN audit_seal AS s ON s.change_id=c.id AND s.organization_id=c.organization_id
            WHERE c.organization_id=NEW.organization_id AND c.action='file.ready'
              AND c.target_id=NEW.id AND c.related_id=NEW.team_id AND c.actor_id=NEW.uploader_id)
        BEGIN SELECT RAISE(ABORT, 'missing file clearance'); END
    """)
    execute(editor, """
        CREATE TRIGGER blob_lifecycle BEFORE UPDATE OF state ON storage_blob
        WHEN NOT ((OLD.state='quarantine' AND NEW.state IN ('ready','rejected','damaged'))
                  OR (OLD.state='ready' AND NEW.state='damaged'))
        BEGIN SELECT RAISE(ABORT, 'invalid file transition'); END
    """)


def remove(apps, editor):
    for trigger in ("blob_lifecycle", "blob_clearance", "blob_identity", "blob_scope"):
        execute(editor, f"DROP TRIGGER {trigger}")
    apps.get_model("organizations", "Rule").objects.using(editor.connection.alias).filter(
        role__system=True, role__team=None, action__in=ACTIONS,
    ).delete()


class Migration(migrations.Migration):
    dependencies = [("storage", "0001_initial"), ("audit", "0002_seal_history")]
    operations = [migrations.RunPython(install, remove)]
