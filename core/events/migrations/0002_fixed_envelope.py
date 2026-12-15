from django.db import migrations
from core.guards_v1 import GuardSQL


class Migration(migrations.Migration):
    dependencies = [("events", "0001_initial")]
    operations = [
        GuardSQL("""
            CREATE TRIGGER immutable_envelope BEFORE UPDATE OF
            id, organization_id, actor_id, correlation, module, kind, version,
            subject_id, revision, occurred_at, available_at ON events_outbox
            BEGIN SELECT RAISE(ABORT, 'immutable event'); END
        """, "DROP TRIGGER immutable_envelope"),
    ]
