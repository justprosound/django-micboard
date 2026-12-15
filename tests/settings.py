from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = "django-insecure-test-key"
DEBUG = True
ALLOWED_HOSTS = ["*"]
SITE_ID = 1
TESTING = True

HUEY = {
    "huey_class": "huey.MemoryHuey",
    "name": "micboard-tests",
    "immediate": True,
}

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.sites",
    "django.contrib.staticfiles",
    "adminsortable2",
    "huey.contrib.djhuey",
    "rest_framework",
    "drf_spectacular",
    "micboard",
    "micboard.chargers",
    "micboard.multitenancy",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "tests.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
            "string_if_invalid": "TEMPLATE ERROR: {0}",
        },
    },
]

# Use in-memory SQLite database for faster test execution
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

# Static files configuration for testing
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "tests" / "staticfiles"

# Media files configuration for testing
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "tests" / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

REST_FRAMEWORK = {"DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema"}

# The committed schema (docs/api/openapi-v1.yaml) is generated with these settings.
# VERSION is the API version, not the package version, so a release bump does not
# make the committed file drift.
SPECTACULAR_SETTINGS = {
    "TITLE": "Micboard REST API",
    "DESCRIPTION": "Read-only REST API for wireless microphone hardware, monitoring and settings.",
    "VERSION": "1",
    "SERVE_INCLUDE_SCHEMA": False,
}
