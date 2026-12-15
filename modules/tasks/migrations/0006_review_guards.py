from django.db import migrations
from core.guards_v1 import GuardSQL


def guard(name, table, event, condition="1"):
    return GuardSQL(
        f"""CREATE TRIGGER {name} BEFORE {event} ON tasks_{table}
        WHEN {condition} BEGIN SELECT RAISE(ABORT, 'invalid review transition'); END""",
        f"DROP TRIGGER {name}",
    )


SEAT = """NEW.seat_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM tasks_task t JOIN organizations_teammember s ON s.team_id=t.team_id
    WHERE t.id=NEW.task_id AND s.id=NEW.seat_id AND s.member_id<>t.author_id
    AND NOT EXISTS (SELECT 1 FROM tasks_assignee a WHERE a.task_id=t.id AND a.member_id=s.member_id)
    AND NOT EXISTS (SELECT 1 FROM tasks_acceptance d WHERE d.task_id=t.id))"""

CURRENT = """r.number=(SELECT MAX(number) FROM tasks_revision WHERE task_id=r.task_id)"""


class Migration(migrations.Migration):
    dependencies = [("tasks", "0005_review_acceptance_reviewer_and_more")]
    operations = [
        guard("reviewer_insert", "reviewer", "INSERT", SEAT),
        guard("reviewer_update", "reviewer", "UPDATE", SEAT),
        guard("review_scope", "review", "INSERT", f"""
          EXISTS (SELECT 1 FROM tasks_review WHERE id=NEW.id)
          OR NOT EXISTS (
            SELECT 1 FROM tasks_revision r JOIN tasks_task t ON t.id=r.task_id
            JOIN tasks_reviewer v ON v.task_id=t.id
            JOIN organizations_teammember s ON s.id=v.seat_id AND s.team_id=t.team_id
            WHERE r.id=NEW.revision_id AND {CURRENT} AND v.grant=NEW.grant
            AND s.member_id=NEW.reviewer_id AND t.expected_result=NEW.criterion
            AND NOT EXISTS (SELECT 1 FROM tasks_acceptance d WHERE d.task_id=t.id)
            AND NEW.sequence=(SELECT COALESCE(MAX(sequence),0)+1 FROM tasks_review WHERE revision_id=r.id)
          )"""),
        guard("acceptance_scope", "acceptance", "INSERT", f"""
          EXISTS (SELECT 1 FROM tasks_acceptance WHERE task_id=NEW.task_id)
          OR NOT EXISTS (
            SELECT 1 FROM tasks_review c JOIN tasks_revision r ON r.id=c.revision_id
            JOIN tasks_reviewer v ON v.task_id=r.task_id AND v.grant=c.grant
            JOIN organizations_teammember s ON s.id=v.seat_id AND s.member_id=c.reviewer_id
            JOIN organizations_membership m ON m.id=c.reviewer_id
            JOIN organizations_accesschange a ON a.id=NEW.change_id AND a.actor_id=m.user_id
            WHERE c.id=NEW.review_id AND c.passed=1 AND r.task_id=NEW.task_id AND {CURRENT}
            AND a.organization_id=m.organization_id AND a.action='tasks.accepted'
            AND a.target_id=NEW.task_id AND a.related_id=r.id
            AND c.sequence=(SELECT MAX(sequence) FROM tasks_review WHERE revision_id=r.id)
          )"""),
        guard("accepted_final", "revision", "INSERT",
              "EXISTS (SELECT 1 FROM tasks_acceptance WHERE task_id=NEW.task_id)"),
        *[guard(f"{table}_no_{event}", table, event)
          for table in ("review", "acceptance") for event in ("UPDATE", "DELETE")],
    ]
