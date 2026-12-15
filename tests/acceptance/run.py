"""Launch a private loopback PostgreSQL instance and run the E protocol."""
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile

import psycopg
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[2]
BIN = Path(os.environ.get("KAIRO_PG_BIN", "C:/Program Files/PostgreSQL/16/bin"))
PYTHON = sys.executable
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return str(sock.getsockname()[1])


def run(*args, env, timeout=120):
    if args[0] == BIN/"pg_ctl":
        subprocess.run(args, cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=True, timeout=timeout, creationflags=FLAGS)
        return
    result = subprocess.run(args, cwd=ROOT, env=env, capture_output=True, timeout=timeout, creationflags=FLAGS)
    if result.returncode or args[0] == PYTHON or args[0] == BIN/"postgres":
        print((result.stdout+result.stderr).decode("utf8", "replace"), flush=True)
    result.check_returncode()


def cluster(tmp):
    db = tmp/"cluster"
    pwfile = tmp/"pw"
    password = secrets.token_urlsafe(32)
    pwfile.write_text(password+"\n", encoding="ascii")
    pgport = port()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PG", "PYTHONOPTIMIZE"))}
    env.update(PGHOST="127.0.0.1", PGPORT=pgport, PGUSER="kairo_admin", PGPASSWORD=password,
               KAIRO_E_USER="kairo_admin", KAIRO_E_PASSWORD=password, KAIRO_E_PORT=pgport,
               KAIRO_E_DATABASE="kairo_e", KAIRO_E_MAIL=str(tmp/"mail"),
               DJANGO_SETTINGS_MODULE="config.acceptance", DJANGO_SECRET_KEY=secrets.token_urlsafe(64),
               HTTPS_ONLY="0", PYTHONPATH=str(ROOT), PYTHONUTF8="1", STORAGE_KEY=Fernet.generate_key().decode(),
               TOTP_KEY=Fernet.generate_key().decode())
    run(BIN/"postgres", "--version", env=env)
    run(BIN/"initdb", "-D", db, "-U", "kairo_admin", "--pwfile", pwfile,
        "--auth=scram-sha-256", "--encoding=UTF8", "--locale=C",
        "--locale-provider=icu", "--icu-locale=ru", env=env)
    pwfile.unlink()
    ctl = [BIN/"pg_ctl", "-D", db, "-w", "-t", "30"]
    try:
        run(*ctl, "start", "-l", tmp/"pg.log", "-o",
            f"-p {pgport} -h 127.0.0.1 -k .", env=env)
        with psycopg.connect(host="127.0.0.1", port=pgport, user="kairo_admin", password=password,
                             dbname="postgres", autocommit=True) as conn:
            app_password = secrets.token_urlsafe(32)
            conn.execute(psycopg.sql.SQL("CREATE ROLE kairo_app LOGIN PASSWORD {}").format(
                psycopg.sql.Literal(app_password)))
            for name in ("kairo_e", "kairo_restore"):
                conn.execute("CREATE DATABASE "+name)
        run(PYTHON, "manage.py", "check", "--database", "default", env=env)
        run(PYTHON, "manage.py", "migrate", "--noinput", "--verbosity", "0", env=env)
        print("Migrated", flush=True)
        if "--skip-tests" not in sys.argv:
            run(PYTHON, "-m", "pytest", "tests/test_tasks.py", "tests/test_rest.py",
                "tests/test_objects.py", "tests/test_audit_storage.py", "tests/test_jobs.py",
                "-q", "--tb=short", env=env, timeout=300)
        (tmp/"mail").mkdir()
        for name in ("kairo_e", "kairo_restore"):
            if name == "kairo_restore":
                run(BIN/"pg_dump", "-Fc", "--no-owner", "--no-acl", "-f", tmp/"copy.dump", "kairo_e", env=env)
                run(BIN/"pg_restore", "--exit-on-error", "--no-owner", "--no-privileges",
                    "-d", name, tmp/"copy.dump", env=env)
            with psycopg.connect(host="127.0.0.1", port=pgport, user="kairo_admin", password=password,
                                 dbname=name) as conn:
                conn.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
                conn.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO kairo_app")
                conn.execute("REVOKE ALL ON django_migrations FROM kairo_app")
                conn.execute("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO kairo_app")
            runtime = {k: v for k, v in env.items() if not k.startswith("PG")}
            runtime.update(KAIRO_E_DATABASE=name, KAIRO_E_USER="kairo_app", KAIRO_E_PASSWORD=app_password)
            run(PYTHON, "tests/acceptance/stage.py", env=runtime)
    finally:
        if (db/"postmaster.pid").exists():
            run(*ctl, "stop", "-m", "fast", env=env)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="kairo-e-") as folder:
        cluster(Path(folder))
