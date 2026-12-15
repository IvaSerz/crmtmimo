"""One-shot operator command for the local SQLite profile."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time

from .archive import backup_key, pack, sha256, unpack


def snapshot(source, stage):
    if not source.is_file():
        raise FileNotFoundError
    with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro", uri=True)) as src:
        with closing(sqlite3.connect(stage)) as dst:
            src.execute("BEGIN")
            stamp = datetime.now(timezone.utc)
            src.execute("SELECT COUNT(*) FROM django_migrations").fetchone()
            src.backup(dst, pages=256)
            dst.execute("PRAGMA journal_mode=DELETE")
    return stamp.isoformat()


def examine(stage, preparing):
    import django
    from django.conf import settings
    from django.db import connections

    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
    settings.DATABASES["default"]["NAME"] = stage
    django.setup()
    from . import checks
    try:
        if preparing:
            checks.structural()
            checks.discard_credentials()
        return checks.inspect()
    finally:
        connections.close_all()


def publish(stage, target):
    if any(os.path.lexists(str(target)+suffix) for suffix in ("-wal", "-shm", "-journal")):
        raise FileExistsError
    stage.chmod(0o600)
    with stage.open("rb+") as stream:
        os.fsync(stream.fileno())
    # Same volume, complete file, no replacement even if another publisher wins.
    os.link(stage, target)
    if os.name == "posix":
        fd = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def run(args):
    started = time.monotonic()
    key = backup_key()
    preparing = args.command == "backup"
    if preparing and args.directory is not None:
        filename = datetime.now(timezone.utc).strftime("core-%Y%m%dT%H%M%S%fZ.kairo")
        args.archive = args.directory / filename
    target = args.archive if preparing else getattr(args, "target", None)
    if target:
        if os.path.lexists(target):
            raise FileExistsError
        target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent if target else None) as folder:
        stage = Path(folder)/"stage.sqlite3"
        if preparing:
            stamp = snapshot(args.source, stage)
            checks = examine(stage, True)
            manifest = {"snapshot_utc": stamp, "database_sha256": sha256(stage), "checks": checks}
            packed = Path(folder)/"snapshot.kairo"
            pack(stage, packed, manifest, key)
            # Authenticate and hash the actual archive before making it available.
            recovered, digest = unpack(packed, Path(folder)/"roundtrip.sqlite3", key)
            if recovered != manifest:
                raise ValueError("Roundtrip mismatch")
            publish(packed, target)
        else:
            manifest, digest = unpack(args.archive, stage, key, args.sha256)
            if examine(stage, False) != manifest["checks"] or sha256(stage) != manifest["database_sha256"]:
                raise ValueError("Snapshot changed")
            if target:
                publish(stage, target)
    return {"operation": args.command, "archive": args.archive.name, "archive_sha256": digest,
            "database_sha256": manifest["database_sha256"], "snapshot_utc": manifest["snapshot_utc"],
            "counts": manifest["checks"]["counts"], "seconds": round(time.monotonic()-started, 4)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("backup", "verify", "restore"):
        cmd = commands.add_parser(name)
        if name == "backup":
            output = cmd.add_mutually_exclusive_group(required=True)
            output.add_argument("archive", type=Path, nargs="?")
            output.add_argument("--directory", type=Path, help="Generate an archive name in this directory")
            cmd.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1]/"local.sqlite3")
        else:
            cmd.add_argument("archive", type=Path)
            cmd.add_argument("--sha256", help="Trusted external SHA-256 of the encrypted archive")
        if name == "restore":
            cmd.add_argument("--target", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = run(args)
    except FileExistsError:
        sys.exit("Destination or SQLite sidecar already exists. Choose a new path.")
    except Exception as exc:
        sys.exit(f"Recovery operation failed ({type(exc).__name__}). Check keys, permissions, schema and integrity.")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
