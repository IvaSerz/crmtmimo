"""Run one phase on a migrated database, as the application role."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from wsgiref.simple_server import make_server, WSGIRequestHandler

from django.core.wsgi import get_wsgi_application
from django.contrib.staticfiles.handlers import StaticFilesHandler


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


def main():
    app = StaticFilesHandler(get_wsgi_application())
    from django.contrib.sessions.models import Session
    from django.db import connection
    from core.accounts.models import BackupCode, Ticket
    from core.identity.models import User
    from core.jobs.worker import run_batch
    from core.audit.services import verify_chain
    from core.events.models import Outbox
    from core.organizations.models import Organization
    from modules.tasks.models import Acceptance

    work = Path(os.environ["KAIRO_E_MAIL"])
    restored = os.environ["KAIRO_E_DATABASE"] == "kairo_restore"
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal AND tgenabled='O'")
        assert cursor.fetchone()[0] == 50
    if restored:
        Session.objects.all().delete()
        Ticket.objects.all().delete()
        BackupCode.objects.all().delete()
    else:
        ids = {}
        for name in ("operator", "admin", "other"):
            create = User.objects.create_superuser if name == "operator" else User.objects.create_user
            ids[name] = str(create(name+"@example.org", "Acceptance-only-456!").pk)
        (work/"ids.json").write_text(json.dumps(ids))

    def heads():
        return {str(org.pk): verify_chain(org.pk) for org in Organization.objects.all()}

    checkpoint = work/"heads.json"
    if restored:
        assert heads() == json.loads(checkpoint.read_text())
    with make_server("127.0.0.1", 0, app, handler_class=Quiet) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        env = {k: v for k, v in os.environ.items() if k in (
            "PATH", "Path", "SystemRoot", "SYSTEMROOT", "HOME", "USERPROFILE", "TEMP", "TMP",
            "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "E2E_CHANNEL", "PLAYWRIGHT_BROWSERS_PATH")}
        env.update(E_WORK=str(work), E_PYTHON=sys.executable, E_URL=f"http://127.0.0.1:{server.server_port}",
                   E_PHASE="restore" if restored else "create")
        with subprocess.Popen(["node", "tests/acceptance/scenario.js"], env=env) as node:
            try:
                deadline = time.monotonic()+80
                while node.poll() is None:
                    if time.monotonic() > deadline:
                        raise TimeoutError("Playwright")
                    if not restored:
                        run_batch(limit=100, seconds=5)
                    time.sleep(.25)
                if node.returncode:
                    raise RuntimeError("Browser scenario failed")
            finally:
                if node.poll() is None:
                    node.kill()
                server.shutdown()
    assert Acceptance.objects.count() == 1
    assert Outbox.objects.filter(kind="tasks.accepted").count() == 1
    chains = heads()
    assert len(chains) == 2
    if not restored:
        checkpoint.write_text(json.dumps(chains))
    print(env["E_PHASE"], "OK: 2 organizations, 1 acceptance, 1 event, 2 verified chains")


if __name__ == "__main__":
    main()
