"""Provision local-only keys without printing or overwriting them."""
import secrets
from pathlib import Path

from cryptography.fernet import Fernet

base = Path(__file__).resolve().parents[1] / "private"
base.mkdir(parents=True, mode=0o700, exist_ok=True)
for name, key in (
    ("backup.key", Fernet.generate_key()),
    ("totp.key", Fernet.generate_key()),
    ("storage.key", Fernet.generate_key()),
    ("django.key", secrets.token_urlsafe(64).encode()),
):
    path = base / name
    try:
        with path.open("xb") as stream:
            path.chmod(0o600)
            stream.write(key)
    except FileExistsError:
        if not path.stat().st_size:
            raise RuntimeError(f"Empty key file: {name}")
