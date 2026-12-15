from django.db import migrations
from core.guards_v1 import GuardSQL


class Migration(migrations.Migration):
    dependencies = [("directory", "0001_initial"), ("objects", "0002_guards")]
    operations = [
        GuardSQL("""
            CREATE TRIGGER profile_binding BEFORE INSERT ON objects_record
            WHEN NEW.kind='directory.profile' AND (
                NEW.local_id<>NEW.team_id OR NOT EXISTS (
                    SELECT 1 FROM directory_teamprofile WHERE team_id=NEW.local_id))
            BEGIN SELECT RAISE(ABORT, 'missing profile'); END
        """, "DROP TRIGGER profile_binding"),
        GuardSQL("""
            CREATE TRIGGER profile_protect BEFORE DELETE ON directory_teamprofile
            WHEN EXISTS (SELECT 1 FROM objects_record
                         WHERE kind='directory.profile' AND local_id=OLD.team_id)
            BEGIN SELECT RAISE(ABORT, 'registered profile'); END
        """, "DROP TRIGGER profile_protect"),
        GuardSQL("""
            CREATE TRIGGER profile_revision BEFORE UPDATE ON directory_teamprofile
            BEGIN
                SELECT RAISE(ABORT, 'invalid profile update')
                WHERE NEW.team_id<>OLD.team_id OR EXISTS (
                    SELECT 1 FROM objects_record WHERE kind='directory.profile'
                    AND local_id=OLD.team_id AND archived_at IS NOT NULL
                );
                UPDATE objects_record SET revision=revision+1
                WHERE kind='directory.profile' AND local_id=OLD.team_id;
            END
        """, "DROP TRIGGER profile_revision"),
    ]
