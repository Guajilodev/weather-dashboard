import os


def env_str(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    return int(raw) if raw else default


def env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    return float(raw) if raw else default


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "t", "yes", "y", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    raw = os.environ.get(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


SECRET_KEY = env_str("DJANGO_SECRET_KEY", "insecure-development-key-change-me")
DEBUG = env_bool("DJANGO_DEBUG", False)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,backend,frontend")
CSRF_TRUSTED_ORIGINS = env_list(
    "DJANGO_CSRF_TRUSTED_ORIGINS",
    "http://localhost:8080,http://127.0.0.1:8080",
)
CSRF_FAILURE_VIEW = "config.views.csrf_failure"
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
DATA_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024

INSTALLED_APPS = [
    "daphne",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "rest_framework",
    "channels",
    "weather",
    "assistant",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
]

SESSION_ENGINE = "django.contrib.sessions.backends.cache"
SESSION_COOKIE_NAME = env_str("SESSION_COOKIE_NAME", "wd_sid")
CSRF_COOKIE_NAME = env_str("CSRF_COOKIE_NAME", "wd_csrf")
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SECURE_COOKIES = env_bool("DJANGO_SECURE_COOKIES", False)
SESSION_COOKIE_SECURE = SECURE_COOKIES
CSRF_COOKIE_SECURE = SECURE_COOKIES

ROOT_URLCONF = "config.urls"
ASGI_APPLICATION = "config.asgi.application"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env_str("POSTGRES_DB", "weather"),
        "USER": env_str("POSTGRES_USER", "weather"),
        "PASSWORD": env_str("POSTGRES_PASSWORD", "weather_dev_password"),
        "HOST": env_str("POSTGRES_HOST", "db"),
        "PORT": env_str("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
    }
}

REDIS_HOST = env_str("REDIS_HOST", "redis")
REDIS_PORT = env_str("REDIS_PORT", "6379")
REDIS_CACHE_DB = env_str("REDIS_CACHE_DB", "0")
REDIS_CHANNELS_DB = env_str("REDIS_CHANNELS_DB", "1")
REDIS_CELERY_DB = env_str("REDIS_CELERY_DB", "2")
REDIS_URL = f"redis://{REDIS_HOST}:{REDIS_PORT}"

WEATHER_FETCH_INTERVAL_SECONDS = env_int("WEATHER_FETCH_INTERVAL_SECONDS", 30)
WEATHER_ERROR_CACHE_TTL_SECONDS = env_int("WEATHER_ERROR_CACHE_TTL_SECONDS", 15)
WEATHER_TRACKED_CITY_WINDOW_MINUTES = env_int("WEATHER_TRACKED_CITY_WINDOW_MINUTES", 10)
WEATHER_SERIES_HOURS = env_int("WEATHER_SERIES_HOURS", 24)
WEATHER_SEED_CITIES = env_list(
    "WEATHER_SEED_CITIES",
    "Buenos Aires,Madrid,Ciudad de México,Bogotá,Santiago,Lima",
)
WEATHER_CITY_MAX_LENGTH = 80
WEATHER_MAX_CITIES_PER_REQUEST = 3
WEATHER_CITY_PATTERN = rf"^[A-Za-zÀ-ÖØ-öø-ÿ0-9\s.'\-]{{2,{WEATHER_CITY_MAX_LENGTH}}}$"

OPEN_METEO_BASE_URL = env_str("OPEN_METEO_BASE_URL", "https://api.open-meteo.com/v1/forecast")
GEOCODING_SEARCH_URL = env_str(
    "GEOCODING_SEARCH_URL", "https://geocoding-api.open-meteo.com/v1/search"
)
OPEN_METEO_TIMEOUT_SECONDS = env_float("OPEN_METEO_TIMEOUT_SECONDS", 5.0)
# Horas de cierre más reciente con las que /api/dashboard-data/ completa la
# serie de una ciudad con menos de dos observaciones en la ventana (S4).
WEATHER_RECENT_HOURS = env_int("WEATHER_RECENT_HOURS", 4)
WEATHER_FORECAST_CACHE_TTL_SECONDS = env_int("WEATHER_FORECAST_CACHE_TTL_SECONDS", 1800)
WEATHER_GEOCODING_CACHE_TTL_SECONDS = env_int("WEATHER_GEOCODING_CACHE_TTL_SECONDS", 3600)

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": f"{REDIS_URL}/{REDIS_CACHE_DB}",
        "KEY_PREFIX": "weather",
        "TIMEOUT": WEATHER_FETCH_INTERVAL_SECONDS,
    }
}

CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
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

CELERY_BROKER_URL = f"{REDIS_URL}/{REDIS_CELERY_DB}"
CELERY_TASK_IGNORE_RESULT = True
CELERY_TASK_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TIMEZONE = "UTC"
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_BEAT_SCHEDULE = {
    "weather.refresh_tracked_cities": {
        "task": "weather.refresh_tracked_cities",
        "schedule": float(WEATHER_FETCH_INTERVAL_SECONDS),
        "options": {"expires": WEATHER_FETCH_INTERVAL_SECONDS * 2},
    },
}

LLM_MODEL = env_str("LLM_MODEL", "groq/openai/gpt-oss-20b")
LLM_API_KEY = env_str("LLM_API_KEY", "")
LLM_TIMEOUT_SECONDS = env_float("LLM_TIMEOUT_SECONDS", 30.0)
LLM_MAX_TOOL_ITERATIONS = env_int("LLM_MAX_TOOL_ITERATIONS", 4)
LLM_MAX_OUTPUT_TOKENS = env_int("LLM_MAX_OUTPUT_TOKENS", 1500)
LLM_TEMPERATURE = env_float("LLM_TEMPERATURE", 0.0)
AGENT_TOOL_PAYLOAD_MAX_CHARS = 2000

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "UNAUTHENTICATED_USER": None,
    "EXCEPTION_HANDLER": "config.exceptions.api_exception_handler",
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.ScopedRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": env_str("API_RATE_LIMIT", "120/min"),
        "chat": env_str("CHAT_RATE_LIMIT", "20/min"),
    },
}

TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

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
        "django.request": {"handlers": ["console"], "level": "WARNING", "propagate": False},
    },
}
