"""Immutable endpoints, closed tenant boundaries and acyclic directed subgraphs."""
from django.db import migrations
from core.guards_v1 import execute


TRIGGERS = {
    "object_scope": """
        BEFORE INSERT ON objects_record
        WHEN NOT EXISTS (SELECT 1 FROM organizations_team
            WHERE id=NEW.team_id AND organization_id=NEW.organization_id)
            OR (NEW.kind='core.team' AND NEW.local_id<>NEW.team_id)
        BEGIN SELECT RAISE(ABORT, 'invalid object scope'); END""",
    "object_identity_fixed": """
        BEFORE UPDATE OF id, organization_id, team_id, local_id, kind ON objects_record
        WHEN OLD.id<>NEW.id OR OLD.organization_id<>NEW.organization_id
          OR OLD.team_id<>NEW.team_id OR OLD.local_id<>NEW.local_id OR OLD.kind<>NEW.kind
        BEGIN SELECT RAISE(ABORT, 'immutable object identity'); END""",
    "edge_fixed": """
        BEFORE UPDATE ON objects_edge
        BEGIN SELECT RAISE(ABORT, 'immutable edge'); END""",
    "edge_scope": """
        BEFORE INSERT ON objects_edge
        WHEN (SELECT count(*) FROM objects_record
              WHERE id IN (NEW.source_id,NEW.target_id)
                AND organization_id=NEW.organization_id AND archived_at IS NULL) <> 2
        BEGIN SELECT RAISE(ABORT, 'invalid endpoints'); END""",
    "edge_symmetric": """
        BEFORE INSERT ON objects_edge
        WHEN NEW.kind='related' AND NEW.source_id>NEW.target_id
        BEGIN SELECT RAISE(ABORT, 'noncanonical pair'); END""",
    "edge_cycle": """
        BEFORE INSERT ON objects_edge
        WHEN NEW.kind IN ('depends_on','blocks','part_of','version_of')
        BEGIN
            SELECT RAISE(ABORT, 'object cycle') WHERE EXISTS (
                WITH RECURSIVE
                arcs(a,b) AS (
                    SELECT CASE kind WHEN 'blocks' THEN target_id ELSE source_id END,
                           CASE kind WHEN 'blocks' THEN source_id ELSE target_id END
                      FROM objects_edge
                     WHERE organization_id=NEW.organization_id AND
                       (kind=NEW.kind OR (NEW.kind IN ('blocks','depends_on')
                                          AND kind IN ('blocks','depends_on')))
                ),
                reachable(id) AS (
                    SELECT CASE NEW.kind WHEN 'blocks' THEN NEW.source_id ELSE NEW.target_id END
                    UNION
                    SELECT arcs.b FROM reachable JOIN arcs ON arcs.a=reachable.id
                )
                SELECT 1 FROM reachable
                WHERE id=CASE NEW.kind WHEN 'blocks' THEN NEW.target_id ELSE NEW.source_id END
            );
        END""",
}


def install(apps, editor):
    if editor.connection.vendor not in ("sqlite", "postgresql"):
        raise NotImplementedError("Graph constraints require a tested database adapter")
    for name, body in TRIGGERS.items():
        execute(editor, f"CREATE TRIGGER {name} {body}")


def remove(apps, editor):
    for name in reversed(TRIGGERS):
        execute(editor, f"DROP TRIGGER {name}")


class Migration(migrations.Migration):
    dependencies = [("objects", "0001_initial")]
    operations = [migrations.RunPython(install, remove)]
