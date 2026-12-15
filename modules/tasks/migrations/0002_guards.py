from django.db import migrations
from core.guards_v1 import GuardSQL


class Migration(migrations.Migration):
    dependencies = [("tasks", "0001_initial")]
    operations = [
        GuardSQL(
            """CREATE TRIGGER task_author_guard BEFORE INSERT ON tasks_task
            WHEN NOT EXISTS (
              SELECT 1 FROM organizations_teammember s
              JOIN organizations_team t ON t.id=s.team_id
              JOIN organizations_membership m ON m.id=s.member_id
              WHERE t.id=NEW.team_id AND m.id=NEW.author_id
              AND m.organization_id=t.organization_id AND m.active=1
            ) OR length(trim(NEW.title))=0 OR length(trim(NEW.expected_result))=0
            BEGIN SELECT RAISE(ABORT, 'invalid task'); END""",
            "DROP TRIGGER task_author_guard",
        ),
        GuardSQL(
            """CREATE TRIGGER task_scope_fixed BEFORE UPDATE OF team_id,author_id ON tasks_task
            BEGIN SELECT RAISE(ABORT, 'fixed task scope'); END""",
            "DROP TRIGGER task_scope_fixed",
        ),
        GuardSQL(
            """CREATE TRIGGER task_seat_guard BEFORE INSERT ON tasks_assignee
            WHEN NOT EXISTS (
              SELECT 1 FROM tasks_task a
              JOIN organizations_teammember s ON s.team_id=a.team_id
              JOIN organizations_membership m ON m.id=s.member_id
              JOIN organizations_team t ON t.id=a.team_id
              WHERE a.id=NEW.task_id AND s.id=NEW.seat_id AND m.id=NEW.member_id
              AND m.organization_id=t.organization_id AND m.active=1 AND m.id<>a.author_id
            ) BEGIN SELECT RAISE(ABORT, 'invalid task assignment'); END""",
            "DROP TRIGGER task_seat_guard",
        ),
        GuardSQL(
            """CREATE TRIGGER task_assignment_fixed BEFORE UPDATE ON tasks_assignee
            WHEN NEW.task_id<>OLD.task_id OR NEW.member_id<>OLD.member_id OR NEW.seat_id IS NOT NULL
            BEGIN SELECT RAISE(ABORT, 'fixed task assignment'); END""",
            "DROP TRIGGER task_assignment_fixed",
        ),
    ]
