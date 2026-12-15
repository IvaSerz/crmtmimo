from django.db import migrations
from core.guards_v1 import GuardSQL


class Migration(migrations.Migration):
    dependencies = [("jobs", "0001_initial"), ("events", "0002_fixed_envelope")]
    operations = [
        GuardSQL("""
            CREATE TRIGGER immutable_job_route BEFORE UPDATE OF
            id, event_id, consumer, module ON jobs_job
            BEGIN SELECT RAISE(ABORT, 'immutable route'); END
        """, "DROP TRIGGER immutable_job_route"),
    ]
