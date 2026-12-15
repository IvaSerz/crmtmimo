import pytest
from cryptography.fernet import Fernet
from django.contrib.sessions.backends.db import SessionStore
from django.utils.timezone import now

from core.identity.models import LoginSession


@pytest.fixture
def verified():
    """Simulate a completed challenge for isolated organization service tests."""
    def bind(*users):
        for user in users:
            session = SessionStore()
            session.create()
            user._login_key = session.session_key
            LoginSession.objects.create(user=user, session_id=user._login_key, verified_at=now())
    return bind


@pytest.fixture
def auth_config(settings):
    settings.TOTP_KEY = Fernet.generate_key()
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
