"""Base Django settings for Pathogens Portal project.

This file is shared by all environments and is environment-agnostic.
Environment-specific overrides should live in `development.py` and `production.py`.

For more information on Django settings, see:
https://docs.djangoproject.com/en/5.2/topics/settings/

For a full list of settings and their values, see:
https://docs.djangoproject.com/en/5.2/ref/settings/
"""

import sys
from pathlib import Path

import environ
import structlog

from core.log_processors import drop_successful_health_checks

# ENVIRONMENT
# ------------------------------------------------------------------------------
# Project root (build paths like this: BASE_DIR / "subdir")
BASE_DIR = Path(__file__).resolve().parents[2]

# Initialise environment variables
env = environ.Env()

# Read environment variables from .env file
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("SECRET_KEY")

# INTERNATIONALISATION (https://docs.djangoproject.com/en/5.2/topics/i18n/)
# ------------------------------------------------------------------------------
LANGUAGE_CODE = "en-gb"
TIME_ZONE = "Europe/Stockholm"
USE_I18N = True
USE_TZ = True


# Django allauth settings, can be overridden in environment-specific settings files.
# Reference: https://docs.allauth.org/en/dev/account/configuration.html
# ------------------------------------------------------------------------------
ALLAUTH_BASE_URL = "accounts/"  # not official setting, used to prefix in core/urls.py
ACCOUNT_ADAPTER = "core.allauth.adapters.SppAllauthAdapter"
ACCOUNT_LOGIN_METHODS = {"username", "email"}
ACCOUNT_LOGOUT_ON_PASSWORD_CHANGE = True
ACCOUNT_AUTHENTICATED_LOGIN_REDIRECTS = False
ACCOUNT_REAUTHENTICATION_REQUIRED = True
ACCOUNT_REAUTHENTICATION_METHODS = {"password", "mfa"}
ACCOUNT_CHANGE_EMAIL = True
ACCOUNT_EMAIL_UNKNOWN_ACCOUNTS = False
ACCOUNT_EMAIL_NOTIFICATIONS = True
ACCOUNT_EMAIL_VERIFICATION_BY_CODE_ENABLED = True
ACCOUNT_EMAIL_VERIFICATION_SUPPORTS_RESEND = True
ACCOUNT_EMAIL_CONFIRMATION_AUTHENTICATED_REDIRECT_URL = f"/{ALLAUTH_BASE_URL}email/"

# The following settings are not relevant for us as the SignUp is disabled, but they are
# required by allauth when `ACCOUNT_EMAIL_VERIFICATION_BY_CODE_ENABLED` is set to `True`.
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
ACCOUNT_SIGNUP_FIELDS = ["username*", "email*", "password1*", "password2*"]


# Django allauth MFA settings, can be overridden in environment-specific settings files.
# Reference: https://docs.allauth.org/en/latest/mfa/configuration.html
# ------------------------------------------------------------------------------
MFA_ADAPTER = "core.allauth.adapters.SppMFAAdapter"
MFA_ALLOW_UNVERIFIED_EMAIL = False
MFA_REAUTHENTICATION_REQUIRED = True

# This is not an official allauth setting, but the MFA_SECRET_KEY is used in the
# SppMFAAdapter to encrypt/decrypt MFA secrets before storing them in the database.
# It must be a list of 32-byte URL-safe base64-encoded secret keys generated using
# Fernet.generate_key(). Though typically it will contain a single key, reading it
# as list allows for multiple keys to be provided as a comma-separated list in the
# .env file for key rotation.
MFA_SECRET_KEY = env.list("MFA_SECRET_KEY")

# This setting is not an official allauth setting, but it is used in the
# `RequireMFASetupMiddleware` to determine whether MFA enforcement is enabled.
# It can be overridden in environment-specific settings files.
MFA_ENFORCE = False


# Base WAGTAIL settings, can be overridden in environment-specific settings files.
# ------------------------------------------------------------------------------
WAGTAIL_SITE_NAME = "Swedish Pathogens Portal"
WAGTAILADMIN_URL = "wagtail/"
WAGTAILADMIN_LOGIN_URL = f"/{ALLAUTH_BASE_URL}login/"
WAGTAILUSERS_PASSWORD_ENABLED = False
WAGTAIL_EMAIL_MANAGEMENT_ENABLED = False
WAGTAIL_PASSWORD_MANAGEMENT_ENABLED = False
WAGTAIL_PASSWORD_RESET_ENABLED = False

# not official wagtail setting, but used to modify wagtail publishing/review behaviour
DISABLE_DIRECT_PUBLISH = env.bool("DISABLE_DIRECT_PUBLISH", default=False)
DISABLE_SELF_APPROVAL = env.bool("DISABLE_SELF_APPROVAL", default=False)


# Base Django admin settings, can be overridden in environment-specific settings files.
# ------------------------------------------------------------------------------
INCLUDE_DJANGO_ADMIN = False
DJANGO_ADMIN_URL = "admin/"
LOGIN_URL = f"/{ALLAUTH_BASE_URL}login/"
LOGIN_REDIRECT_URL = f"/{WAGTAILADMIN_URL}"
LOGOUT_REDIRECT_URL = f"/{WAGTAILADMIN_URL}"


# APPS (https://docs.djangoproject.com/en/5.2/ref/settings/#installed-apps)
# ------------------------------------------------------------------------------
DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",  # intcomma and other number/date filters
    "django.contrib.sitemaps",  # provides sitemap class and sitemap view
    "django.contrib.postgres",
]

WAGTAIL_APPS = [
    "wagtail.contrib.forms",
    "wagtail.contrib.redirects",
    "wagtail.contrib.routable_page",
    "wagtail.contrib.typed_table_block",
    "wagtail.embeds",
    "wagtail.sites",
    "wagtail.users",
    "wagtail.snippets",
    "wagtail.documents",
    "wagtail.images",
    "wagtail.search",
    "wagtail.admin",
    "wagtail",
    "modelcluster",
    "taggit",
]

THIRD_PARTY_APPS = [
    "allauth",
    "allauth.account",
    "allauth.mfa",
    "django_htmx",
    "django_structlog",
]

LOCAL_APPS = ["cms"]

INSTALLED_APPS = DJANGO_APPS + WAGTAIL_APPS + THIRD_PARTY_APPS + LOCAL_APPS


# MIDDLEWARE (https://docs.djangoproject.com/en/5.2/ref/settings/#middleware)
# ------------------------------------------------------------------------------
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django_structlog.middlewares.RequestMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "core.allauth.middleware.RequireMFASetupMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
    "wagtail.contrib.redirects.middleware.RedirectMiddleware",
]


# AUTHENTICATION (https://docs.djangoproject.com/en/5.2/topics/auth/)
# ------------------------------------------------------------------------------
AUTHENTICATION_BACKENDS = [
    "allauth.account.auth_backends.AuthenticationBackend",
    "django.contrib.auth.backends.ModelBackend",
]


# URLS
# ------------------------------------------------------------------------------
ROOT_URLCONF = "core.urls"
WSGI_APPLICATION = "core.wsgi.application"


# TEMPLATES (https://docs.djangoproject.com/en/5.2/ref/settings/#templates)
# ------------------------------------------------------------------------------
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "core" / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]


# DATABASES (https://docs.djangoproject.com/en/5.2/ref/settings/#databases)
# ------------------------------------------------------------------------------
DATABASES = {
    "default": {
        **env.db("DATABASE_URL"),
        "CONN_MAX_AGE": env.int("DB_CONN_MAX_AGE", default=0),
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# DATASETS ROOT variable used for portal data storage. Also where
# `manage.py metabolights_fetch` saves studies, and where metabolights_search keeps
# its outputs (in a metabolights_search/ subfolder). Required in production.
DATASETS_ROOT = env("DATASETS_ROOT", default="/datasets")

# Seconds to cache the parsed portal data listing (see portal_data.services.load_all_items).
# New/removed study directories invalidate the cache straight away; this timeout
# bounds how long in-place updates to existing studies can stay stale.
PORTAL_DATA_CACHE_TIMEOUT = env.int("PORTAL_DATA_CACHE_TIMEOUT", default=60 * 60)

# Bundled reference data for the HepaGeNIE dashboard
LIVER_RESOURCE_DATA_ROOT = Path(
    env(
        "LIVER_RESOURCE_DATA_ROOT",
        default=str(BASE_DIR / "dashboard_visualisation" / "liver_resource" / "data"),
    )
).resolve()

# EBI catalogue envelope for `/ebi-index.json` (not a Wagtail Settings form).
# `name` is `EBI_INDEX_NAME` when set, else `WAGTAIL_SITE_NAME`.
# `release` / `release_date` come from git metadata env vars, baked into the
# production image (Dockerfile ARG → ENV).
EBI_INDEX_NAME = env("EBI_INDEX_NAME", default="")
GIT_RELEASE = env("GIT_RELEASE", default="dev")
GIT_RELEASE_DATE = env("GIT_RELEASE_DATE", default="")[:10]


# PASSWORDS (https://docs.djangoproject.com/en/5.2/ref/settings/#auth-password-validators)
# ------------------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


# STATIC FILES (https://docs.djangoproject.com/en/5.2/ref/settings/#static-files)
# ------------------------------------------------------------------------------
# REVIEW: These will depend on our static file serving strategy
STATIC_ROOT = BASE_DIR / "staticfiles"
STATIC_URL = "static/"


# WAGTAIL BASE SETTINGS
# ------------------------------------------------------------------------------
# Allowed image formats for upload via Wagtail admin.
WAGTAILIMAGES_EXTENSIONS = ["jpeg", "jpg", "png", "webp"]
# Default image format conversions of images during rendition.
WAGTAILIMAGES_FORMAT_CONVERSIONS = {
    "jpeg": "webp",
    "jpg": "webp",
    "png": "webp",
    "webp": "webp",
}
# Ask for AI provenance on add, edit, chooser upload, and the multiple uploader.
WAGTAILIMAGES_IMAGE_FORM_BASE = "cms.forms.image.AIImageForm"


# SEARCH (https://docs.wagtail.org/en/stable/topics/search/backends.html)
# ------------------------------------------------------------------------------
# Wagtail's built-in database backend uses native PostgreSQL full-text search,
# under test as well as in dev and prod -- its stemming is what decides which
# words a query matches. AUTO_UPDATE reindexes a page when it is saved or deleted,
# but never backfills: pages that exist before a model is indexed or its
# search_fields change need `manage.py update_index`, which prod-entrypoint.sh runs
# on every start.
WAGTAILSEARCH_BACKENDS = {
    "default": {
        "BACKEND": "wagtail.search.backends.database",
        "AUTO_UPDATE": True,
    }
}


# Logging
# -----------------------------------------------------------------------------------------------
#
# This project uses django-structlog for structured logging.
# https://django-structlog.readthedocs.io/
#
# Usage in app code (module level logger):
#     LOGGER = structlog.get_logger(__name__)
#     LOGGER.error("api_client.fetch_timeout", url=url, error=str(e), exc_info=False)
#
# Note that as these are JSON/structured logs, we aim to pass data as key-value pairs,
# rather than a long string message.

LOGGING = {
    # --------------------------------------------------------------------------------------------
    # General config
    #
    # - Version is required, but only version 1 is supported
    # - disable_existing_loggers: False keeps the default Django loggers alive
    # --------------------------------------------------------------------------------------------
    "version": 1,
    "disable_existing_loggers": False,
    # --------------------------------------------------------------------------------------------
    # Formatters
    #
    # Define how the logs should be formatted.
    # This config defines two formatters: one for console output and one for JSON
    #
    # - "()" specifies a callable that returns a formatter instance
    # - ProcessorFormatter is used to integrate structlog with standard logging
    #   Without it: different formats for structlog and django/lib logs
    # - ConsoleRenderer produces structured logs as easily readable for console
    # - JSONRenderer produces structured logs as JSON
    # - foreign_pre_chain enriches JSON records from plain stdlib logging calls (e.g. Django's)
    #   with the same logger/level/timestamp fields structlog's own records already have.
    #   merge_contextvars also adds the request context bound by the middleware (e.g. request_id).
    # - format_exc_info keeps tracebacks from stdlib logging (e.g. django.request) in JSON.
    # --------------------------------------------------------------------------------------------
    "formatters": {
        "plain_console": {
            "()": structlog.stdlib.ProcessorFormatter,
            "processor": structlog.dev.ConsoleRenderer(),
        },
        "json_formatter": {
            "()": structlog.stdlib.ProcessorFormatter,
            "processor": structlog.processors.JSONRenderer(),
            "foreign_pre_chain": [
                structlog.contextvars.merge_contextvars,
                structlog.stdlib.add_logger_name,
                structlog.stdlib.add_log_level,
                structlog.processors.TimeStamper(fmt="iso"),
                structlog.processors.format_exc_info,
            ],
        },
    },
    # --------------------------------------------------------------------------------------------
    # Handlers
    #
    # All messages are written to stdout only, we do not write any log files (see https://12factor.net/logs).
    # The formatter can differ per environment but defaults to plain_console for local development.
    # --------------------------------------------------------------------------------------------
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "plain_console",
            "stream": sys.stdout,
        },
    },
    # --------------------------------------------------------------------------------------------
    # Loggers
    #
    # Different parts of the application log to different loggers.
    #
    # - The "root" logger is the default logger (entire application)
    #     > Placement of root key is required - inside loggers key not allowed
    # - Setting Non-root loggers to propagate=False to prevent logs being passed to parent loggers
    # - django_structlog and werkzeug loggers are used by the packages called exactly that
    # - werkzeug logger produces access logs (in local development)
    # - django.request is set to ERROR, as django_structlog already logs 4xx responses.
    #     It stays on to catch errors raised outside django_structlog's middleware,
    #     meaning most 5xx are logged twice.
    # --------------------------------------------------------------------------------------------
    "root": {
        "handlers": ["console"],
        "level": "INFO",
    },
    "loggers": {
        "django_structlog": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
        "werkzeug": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        },
        "django.request": {
            "handlers": ["console"],
            "level": "ERROR",
            "propagate": False,
        },
    },
}

# ------------------------------------------------------------------------------------------------
# Structlog configuration
#
# Processors:
# - structlog.contextvars.merge_contextvars pulls request context from middleware
# - structlog.stdlib.filter_by_level ignores logs below the logger's level
# - drop_successful_health_checks drops successful logs for /healthz/ requests by e.g. kube-probe.
# - structlog.processors.TimeStamper(fmt="iso") gives human readable timestamps
#     example: YYYY-MM-DDTHH:MM:SS.sssZ instead of e.g. 1770289147.3015254
# - structlog.stdlib.add_logger_name includes the logger's name
# - structlog.stdlib.add_log_level includes the log level
# - structlog.stdlib.PositionalArgumentsFormatter() allows %-style formatting in logging
# - structlog.processors.StackInfoRenderer() allows stack_info=True in logging calls and
#     could potentially be used for debugging
# - structlog.processors.format_exc_info formats exception info if exc_info=True is used
# - structlog.processors.UnicodeDecoder decodes all byte strings to unicode
# - structlog.stdlib.ProcessorFormatter.wrap_for_formatter is needed when using ProcessorFormatter
#
# logger_factory:
# - structlog.stdlib.LoggerFactory() is needed so that structlog.get_logger(...) returns a logger
#     that is backed by Python’s standard logging system.
# ------------------------------------------------------------------------------------------------
structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.filter_by_level,
        drop_successful_health_checks,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.UnicodeDecoder(),
        structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
    ],
    logger_factory=structlog.stdlib.LoggerFactory(),
    cache_logger_on_first_use=True,
)
