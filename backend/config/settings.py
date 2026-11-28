"""Django settings for the Weather Dashboard backend.

Every tunable is environment-driven and has a safe default, so the stack boots
with a plain `docker compose up` even when no .env file exists.

Naming convention: WEATHER_* governs the weather pipeline, LLM_* governs the
assistant (Part B). See env.example for the full catalogue.
"""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# Environment helpers
# ---------------------------------------------------------------------------
def env_str(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def env_int(name: str, default: int) -> int:
    try:
        return int(os.environ[name])
    except (KeyError, TypeError, ValueError):
        return default


def env_float(name: str, default: float) -> float:
    try:
        return float(os.environ[name])
    except (KeyError, TypeError, ValueError):
        return default


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "t", "yes", "y", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    raw = os.environ.get(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


# ---------------------------------------------------------------------------
# Core
# ---------------------------------------------------------------------------
SECRET_KEY = env_str("DJANGO_SECRET_KEY", "insecure-development-key-change-me")
DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,backend,frontend")
CSRF_TRUSTED_ORIGINS = env_list(
    "DJANGO_CSRF_TRUSTED_ORIGINS",
    "http://localhost:8080,http://127.0.0.1:8080",
)
# A rejected CSRF token must answer with the same JSON envelope as every other
# error, not with Django's default HTML page: the client has one error path.
CSRF_FAILURE_VIEW = "config.views.csrf_failure"

# nginx terminates the browser connection and proxies to Daphne.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# The API is consumed by the React client only; the browsable HTML renderer is
# deliberately disabled so no static-file pipeline is required.
DATA_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024  # 1 MB is plenty for a chat turn

INSTALLED_APPS = [
    "daphne",
    "django.contrib.contenttypes",
    "rest_framework",
    "channels",
    "weather",
    "assistant",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": []},
    }
]

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env_str("POSTGRES_DB", "weather"),
        "USER": env_str("POSTGRES_USER", "weather"),
        "PASSWORD": env_str("POSTGRES_PASSWORD", "weather_dev_password"),
        "HOST": env_str("POSTGRES_HOST", "db"),
        "PORT": env_str("POSTGRES_PORT", "5432"),
        # Reuse connections inside a worker process instead of reconnecting per
        # request, and let Django validate them before use.
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
    }
}

# ---------------------------------------------------------------------------
# Redis: three separate keyspaces
# ---------------------------------------------------------------------------
REDIS_HOST = env_str("REDIS_HOST", "redis")
REDIS_PORT = env_str("REDIS_PORT", "6379")
REDIS_CACHE_DB = env_str("REDIS_CACHE_DB", "0")
REDIS_CHANNELS_DB = env_str("REDIS_CHANNELS_DB", "1")
REDIS_CELERY_DB = env_str("REDIS_CELERY_DB", "2")

REDIS_URL = f"redis://{REDIS_HOST}:{REDIS_PORT}"

# ---------------------------------------------------------------------------
# Weather pipeline
# ---------------------------------------------------------------------------
# The single window that keeps cache TTL, insert-dedupe window and the beat
# interval in agreement. Change it here, not in three places.
WEATHER_FETCH_INTERVAL_SECONDS = env_int("WEATHER_FETCH_INTERVAL_SECONDS", 30)
WEATHER_ERROR_CACHE_TTL_SECONDS = env_int("WEATHER_ERROR_CACHE_TTL_SECONDS", 15)
WEATHER_TRACKED_CITY_WINDOW_MINUTES = env_int("WEATHER_TRACKED_CITY_WINDOW_MINUTES", 10)
WEATHER_SERIES_HOURS = env_int("WEATHER_SERIES_HOURS", 24)
WEATHER_SEED_CITIES = env_list(
    "WEATHER_SEED_CITIES",
    "Buenos Aires,Madrid,Ciudad de México,Bogotá,Santiago,Lima",
)
# Bounds that every endpoint validates against.
WEATHER_CITY_MAX_LENGTH = 80
WEATHER_MAX_CITIES_PER_REQUEST = 3
WEATHER_CITY_PATTERN = r"^[A-Za-zÀ-ÿ0-9\s.'\-]{2,80}$"

OPENWEATHER_API_KEY = env_str("OPENWEATHER_API_KEY", "")
OPENWEATHER_BASE_URL = env_str(
    "OPENWEATHER_BASE_URL", "https://api.openweathermap.org/data/2.5/weather"
)
OPENWEATHER_TIMEOUT_SECONDS = env_float("OPENWEATHER_TIMEOUT_SECONDS", 5.0)
OPENWEATHER_UNITS = env_str("OPENWEATHER_UNITS", "metric")
OPENWEATHER_LANG = env_str("OPENWEATHER_LANG", "es")

# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": f"{REDIS_URL}/{REDIS_CACHE_DB}",
        "KEY_PREFIX": "weather",
        "TIMEOUT": WEATHER_FETCH_INTERVAL_SECONDS,
    }
}

# ---------------------------------------------------------------------------
# Channels (WebSockets)
# ---------------------------------------------------------------------------
CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            # `socket_timeout` is explicit on purpose. channels_redis waits for
            # messages with a blocking `bzpopmin(timeout=brpop_timeout)` (5s), and
            # redis-py 8 defaults `socket_timeout` to exactly 5s too. When both
            # deadlines tie, the read loses the race and raises TimeoutError,
            # which the layer does not catch, so daphne closes every idle
            # WebSocket with 1011 and the live feed silently falls back to REST
            # polling. A socket timeout well above the blocking read keeps the
            # connection alive; it never delays a message, because the server
            # answers the blocking read the moment something is published.
            "hosts": [
                {
                    "address": f"{REDIS_URL}/{REDIS_CHANNELS_DB}",
                    "socket_timeout": 30,
                }
            ],
            "capacity": 1500,
            "expiry": 10,
        },
    }
}

# ---------------------------------------------------------------------------
# Celery
# ---------------------------------------------------------------------------
CELERY_BROKER_URL = f"{REDIS_URL}/{REDIS_CELERY_DB}"
CELERY_TASK_IGNORE_RESULT = True
CELERY_TASK_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TIMEZONE = "UTC"
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_BEAT_SCHEDULE = {
    "weather.refresh_tracked_cities": {
        # Must match the registered task name in weather/tasks.py exactly. Using
        # the default dotted path here silently produces
        # KeyError: '<path>' in the worker on every tick.
        "task": "weather.refresh_tracked_cities",
        "schedule": float(WEATHER_FETCH_INTERVAL_SECONDS),
        # A tick that arrives too late is worthless: drop it instead of
        # accumulating a backlog after the worker was down.
        "options": {"expires": WEATHER_FETCH_INTERVAL_SECONDS * 2},
    },
}

# ---------------------------------------------------------------------------
# Assistant (Part B)
# ---------------------------------------------------------------------------
LLM_MODEL = env_str("LLM_MODEL", "groq/openai/gpt-oss-20b")
LLM_API_KEY = env_str("LLM_API_KEY", "")
LLM_TIMEOUT_SECONDS = env_float("LLM_TIMEOUT_SECONDS", 30.0)
LLM_MAX_TOOL_ITERATIONS = env_int("LLM_MAX_TOOL_ITERATIONS", 4)
LLM_MAX_OUTPUT_TOKENS = env_int("LLM_MAX_OUTPUT_TOKENS", 1500)
LLM_TEMPERATURE = env_float("LLM_TEMPERATURE", 0.0)
# Tool payloads are truncated before being persisted and before being shown to
# the model again, which keeps runs bounded and avoids leaking long blobs.
AGENT_TOOL_PAYLOAD_MAX_CHARS = 2000

# ---------------------------------------------------------------------------
# DRF
# ---------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "UNAUTHENTICATED_USER": None,
    "DEFAULT_PAGINATION_CLASS": "weather.pagination.WeatherPagination",
    "PAGE_SIZE": 20,
    "EXCEPTION_HANDLER": "config.exceptions.api_exception_handler",
}

# ---------------------------------------------------------------------------
# i18n / tz
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "es-ar"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG_LEVEL = env_str("DJANGO_LOG_LEVEL", "INFO")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "verbose": {
            "format": "{asctime} {levelname:<8} {name}: {message}",
            "style": "{",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "verbose",
        },
    },
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
    "loggers": {
        "weather": {"handlers": ["console"], "level": LOG_LEVEL, "propagate": False},
        "assistant": {"handlers": ["console"], "level": LOG_LEVEL, "propagate": False},
        "django.request": {"handlers": ["console"], "level": "WARNING", "propagate": False},
    },
}
