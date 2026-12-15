"""Backend adapter for the fixed BEFORE/RAISE templates in v1 migrations only."""
import re

from django.db import migrations

_CREATE = re.compile(
    r"CREATE TRIGGER (\w+) BEFORE (.+?) ON (\w+) (?:WHEN (.+?) )?"
    r"BEGIN SELECT RAISE\(ABORT, '([^']+)'\)(?: WHERE (.+?))?; ?(.*?)END;?"
)


def execute(editor, ddl):
    if editor.connection.vendor == "sqlite":
        editor.execute(ddl)
        return
    if editor.connection.vendor != "postgresql":
        raise NotImplementedError("Unsupported trigger backend")
    sql = " ".join(ddl.split())
    drop = re.fullmatch(r"DROP TRIGGER (\w+);?", sql)
    if drop:
        # Only the matching trigger depends on this private function.
        editor.execute(f"DROP FUNCTION public.kairo_{drop[1]}() CASCADE")
        return
    match = _CREATE.fullmatch(sql)
    if not match:
        raise ValueError(f"Unknown v1 trigger template: {sql[:64]}")
    name, event, table, when, message, where, extra = match.groups()
    if extra and name != "profile_revision":
        raise ValueError("Unexpected trigger body")
    conditions = []
    for predicate in (when, where):
        if not predicate or predicate == "1":
            continue
        predicate = predicate.replace("hex(zeroblob(32))", "repeat('0',64)")
        predicate = re.sub(r"\b(active|passed)=1\b", r"\1 IS TRUE", predicate)
        predicate = re.sub(r" IS NOT (?=\(|NEW\.|OLD\.)", " IS DISTINCT FROM ", predicate)
        conditions.append(f"({predicate})")
    condition = " AND ".join(conditions) or "TRUE"
    returned = "OLD" if event == "DELETE" else "NEW"
    editor.execute(f"""
        CREATE FUNCTION public.kairo_{name}() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, public AS $guard$
        BEGIN
            IF {condition} THEN
                RAISE EXCEPTION '{message}' USING ERRCODE = '23514';
            END IF;
            {extra}
            RETURN {returned};
        END;
        $guard$
    """)
    editor.execute(f"""CREATE TRIGGER {name} BEFORE {event} ON public.{table}
                       FOR EACH ROW EXECUTE FUNCTION public.kairo_{name}()""")


class GuardSQL(migrations.RunSQL):
    def _run_sql(self, schema_editor, sqls):
        if schema_editor.connection.vendor == "sqlite":
            return super()._run_sql(schema_editor, sqls)
        execute(schema_editor, sqls)
