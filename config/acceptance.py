"""Disposable PostgreSQL acceptance cluster only. Never selected by default."""
import hashlib
import os
from pathlib import Path

from django.core.mail.backends.base import BaseEmailBackend

from .settings import *  # noqa: F403

if os.environ["KAIRO_E_DATABASE"] not in {"kairo_e", "kairo_restore"}:
    raise RuntimeError("Unknown acceptance database")
DATABASES = {"default": {
    "ENGINE": "django.db.backends.postgresql", "HOST": "127.0.0.1",
    "NAME": os.environ["KAIRO_E_DATABASE"], "PORT": int(os.environ["KAIRO_E_PORT"]),
    "USER": os.environ["KAIRO_E_USER"], "PASSWORD": os.environ["KAIRO_E_PASSWORD"],
    "OPTIONS": {"connect_timeout": 5},
}}
EMAIL_BACKEND = "config.acceptance.Mailbox"
EMAIL_FILE_PATH = os.environ["KAIRO_E_MAIL"]
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "testserver"]


class Mailbox(BaseEmailBackend):
    def send_messages(self, email_messages):
        for message in email_messages:
            target = hashlib.sha256(message.to[0].encode()).hexdigest()
            (Path(EMAIL_FILE_PATH) / target).write_text(message.body.splitlines()[-1], encoding="ascii")
        return len(email_messages)
