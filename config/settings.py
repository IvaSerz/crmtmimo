"""Local development only. No deployment defaults."""
import os
from pathlib import Path

from core.contracts import Manifest
from core.storage.consumer import INSPECT
from modules.directory.manifest import DIRECTORY
from modules.directory.binding import profile_exists
from modules.directory_export.manifest import DIRECTORY_EXPORT

from modules.tasks.manifest import TASKS

MODULE_CATALOG = (Manifest("core", "0.16.0", object_types=("core.team",)), DIRECTORY, DIRECTORY_EXPORT, TASKS)
OBJECT_SOURCES = {
    "core.team": lambda team, local_id: team == local_id,
    "directory.profile": profile_exists,
}

BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY") or (BASE_DIR / "private" / "django.key").read_text().strip()
DEBUG = False
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
INSTALLED_APPS = [
    "delegations",
    "frontend",
    "django.contrib.auth",
    "django.contrib.sessions",
    "core.accounts",
    "core.objects",
    "core.events",
    "core.jobs",
    "core.audit",
    "core.storage",
    "rest_framework",
    "drf_spectacular",
    "django.contrib.contenttypes",
    "core.identity",
    "core.organizations",
    "modules.directory",
    "modules.tasks",
]
AUTH_USER_MODEL = "identity.User"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.Argon2PasswordHasher"]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation." + name}
    for name in (
        "UserAttributeSimilarityValidator", "MinimumLengthValidator",
        "CommonPasswordValidator", "NumericPasswordValidator",
    )
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "gateways.rest.middleware.ApiBoundary",
    "core.storage.middleware.BodyLimit",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "core.accounts.security.SessionGuard",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
DATABASES = {"default": {
    "ENGINE": "django.db.backends.sqlite3",
    "NAME": BASE_DIR / "local.sqlite3",
    "OPTIONS": {"transaction_mode": "IMMEDIATE"},
}}
LANGUAGE_CODE = "ru"
TIME_ZONE = "UTC"
USE_TZ = True

SESSION_COOKIE_AGE = 8 * 3600
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = os.getenv("HTTPS_ONLY") == "1"
EMAIL_BACKEND = "django.core.mail.backends.filebased.EmailBackend"
EMAIL_FILE_PATH = BASE_DIR / "private" / "mail"
DEFAULT_FROM_EMAIL = "platform@localhost"
TOTP_KEY = os.getenv("TOTP_KEY")
if not TOTP_KEY and (BASE_DIR / "private" / "totp.key").exists():
    TOTP_KEY = (BASE_DIR / "private" / "totp.key").read_bytes().strip()
DATA_UPLOAD_MAX_MEMORY_SIZE = 65536
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
}]

# Trusted additions supplied by the deployment, never import paths from the DB.
JOB_CONSUMERS = (INSPECT,)

STORAGE_KEY = os.getenv("STORAGE_KEY")
if not STORAGE_KEY and (BASE_DIR / "private" / "storage.key").exists():
    STORAGE_KEY = (BASE_DIR / "private" / "storage.key").read_bytes().strip()
STORAGE_MAX_BYTES = 5 * 1024 * 1024
STORAGE_ORG_BYTES = 50 * 1024 * 1024
DATA_UPLOAD_MAX_NUMBER_FILES = 1
FILE_UPLOAD_MAX_MEMORY_SIZE = STORAGE_MAX_BYTES + 65536
FILE_UPLOAD_HANDLERS = ["django.core.files.uploadhandler.MemoryFileUploadHandler"]

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["gateways.rest.auth.Session"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_VERSIONING_CLASS": "rest_framework.versioning.NamespaceVersioning",
    "DEFAULT_VERSION": "v1",
    "ALLOWED_VERSIONS": ["v1"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "gateways.rest.errors.handle",
    "URL_FORMAT_OVERRIDE": None,
}
SPECTACULAR_SETTINGS = {
    "TITLE": "ТИМиМО / КАИРО",
    "DESCRIPTION": "Session cookie + X-CSRFToken. GET /api/v1/session/ before login and after rotation.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "SERVE_PERMISSIONS": ["rest_framework.permissions.IsAuthenticated"],
    "COMPONENT_SPLIT_REQUEST": True,
    "POSTPROCESSING_HOOKS": ["gateways.rest.schema.responses"],
}
STATIC_URL = "/static/"
