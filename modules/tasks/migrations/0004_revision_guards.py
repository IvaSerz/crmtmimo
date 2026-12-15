from django.db import migrations
from core.guards_v1 import GuardSQL


class Migration(migrations.Migration):
    dependencies = [("tasks", "0003_revision")]
    operations = [
        GuardSQL(
            """CREATE TRIGGER revision_scope BEFORE INSERT ON tasks_revision
            WHEN EXISTS (SELECT 1 FROM tasks_revision WHERE id=NEW.id)
              OR NEW.number<>(SELECT COALESCE(MAX(number),0)+1 FROM tasks_revision
                              WHERE task_id=NEW.task_id)
              OR length(trim(NEW.result)) NOT BETWEEN 1 AND 4000
              OR NOT EXISTS (
                SELECT 1 FROM tasks_assignee a
                JOIN tasks_task t ON t.id=a.task_id
                JOIN organizations_team g ON g.id=t.team_id
                JOIN organizations_teammember s ON s.id=a.seat_id AND s.team_id=g.id
                JOIN organizations_membership m ON m.id=a.member_id AND m.id=s.member_id
                JOIN storage_blob b ON b.team_id=g.id AND b.organization_id=g.organization_id
                WHERE a.id=NEW.assignment_id AND t.id=NEW.task_id
                  AND m.organization_id=g.organization_id AND m.active=1
                  AND b.id=NEW.evidence_id AND b.uploader_id=m.user_id
                  AND b.state='ready' AND b.sha256=NEW.sha256
              )
            BEGIN SELECT RAISE(ABORT, 'invalid task revision'); END""",
            "DROP TRIGGER revision_scope",
        ),
        *[GuardSQL(
            f"""CREATE TRIGGER revision_no_{event} BEFORE {event} ON tasks_revision
            BEGIN SELECT RAISE(ABORT, 'immutable task revision'); END""",
            f"DROP TRIGGER revision_no_{event}",
        ) for event in ("UPDATE", "DELETE")],
    ]
