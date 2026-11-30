"""
Configurações comuns a todos os ambientes.

Os valores sensíveis vêm de variáveis de ambiente (veja .env.example).
Use config.settings.local (padrão do manage.py) ou config.settings.production.
"""

from datetime import timedelta
from pathlib import Path

from corsheaders.defaults import default_headers as default_cors_headers

from common.env import env, env_bool, env_int, env_list, load_env_file

BASE_DIR = Path(__file__).resolve().parent.parent.parent
load_env_file(BASE_DIR / ".env")

SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = False
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "drf_spectacular",
    "apps.accounts",
    "apps.trips",
    "apps.search",
    "apps.itineraries",
    "apps.favorites",
    "apps.notifications",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

# Templates apenas para o Django Admin e o Swagger UI (a interface é o projeto Nuxt).
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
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

WSGI_APPLICATION = "config.wsgi.application"

# PostgreSQL quando POSTGRES_DB estiver definido; SQLite apenas como alternativa local.
if env("POSTGRES_DB"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": env("POSTGRES_DB"),
            "USER": env("POSTGRES_USER", "postgres"),
            "PASSWORD": env("POSTGRES_PASSWORD"),
            "HOST": env("POSTGRES_HOST", "localhost"),
            "PORT": env("POSTGRES_PORT", "5432"),
            "CONN_MAX_AGE": 60,
        }
    }
else:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}}

# Redis: cache de pesquisas e broker do Celery.
REDIS_URL = env("REDIS_URL")
if REDIS_URL:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}}
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "pt-br"
TIME_ZONE = "America/Sao_Paulo"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- API -------------------------------------------------------------------

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework_simplejwt.authentication.JWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "common.pagination.DefaultPagination",
    "EXCEPTION_HANDLER": "common.exceptions.api_exception_handler",
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "30/minute",
        "user": "300/minute",
        "auth": "10/minute",  # login e cadastro (freia tentativas de senha)
        "auth_refresh": "60/minute",  # renovação: acontece a cada abertura/recarga do app
        "search": "20/minute",
    },
}

# JWT: access curto (enviado no header Authorization e mantido só em memória no
# frontend) e refresh em cookie HttpOnly restrito às rotas de autenticação.
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env_int("JWT_ACCESS_MINUTES", 10)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env_int("JWT_REFRESH_DAYS", 7)),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "SIGNING_KEY": SECRET_KEY,
}
JWT_REFRESH_COOKIE = {
    "key": "refresh_token",
    "path": "/api/v1/auth/",
    "httponly": True,
    "secure": env_bool("JWT_COOKIE_SECURE", True),
    "samesite": env("JWT_COOKIE_SAMESITE", "Lax"),
    "domain": env("JWT_COOKIE_DOMAIN") or None,
}

# Inclui as origens do app Capacitor: https://localhost (Android) e capacitor://localhost (iOS).
CORS_ALLOWED_ORIGINS = env_list(
    "CORS_ALLOWED_ORIGINS", "http://localhost:3010,https://localhost,capacitor://localhost"
)
CORS_ALLOW_HEADERS = (*default_cors_headers, "x-client-platform")
CORS_ALLOW_CREDENTIALS = True

SPECTACULAR_SETTINGS = {
    "TITLE": "Planejador de Viagens API",
    "DESCRIPTION": (
        "API do planejador de viagens. Autenticação: obtenha o token de acesso em "
        "`/api/v1/auth/login/` e envie `Authorization: Bearer <token>`. O refresh token "
        "fica em cookie HttpOnly e é renovado em `/api/v1/auth/refresh/`."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "SCHEMA_PATH_PREFIX": r"/api/v1",
    "ENUM_NAME_OVERRIDES": {
        "OfferCategoryEnum": "apps.search.models.Offer.Category",
        "OfferKindEnum": "apps.search.models.Offer.Kind",
        "DataKindEnum": "apps.search.models.Offer.DataKind",
        "PriceUnitEnum": "apps.search.models.Offer.PriceUnit",
        "DirectionEnum": "apps.search.models.Offer.Direction",
        "SearchStatusEnum": "apps.search.models.SearchJob.Status",
    },
}

# --- Pesquisa e Celery ---------------------------------------------------------

# Provedores ativos (caminhos de classe separados por vírgula). Padrão: demonstração.
SEARCH_PROVIDERS = env_list(
    "SEARCH_PROVIDERS",
    "apps.search.providers.flights.demo.DemoFlightProvider,"
    "apps.search.providers.buses.demo.DemoBusProvider,"
    "apps.search.providers.accommodations.demo.DemoAccommodationProvider,"
    "apps.search.providers.restaurants.demo.DemoRestaurantProvider,"
    "apps.search.providers.attractions.demo.DemoAttractionProvider",
)
SEARCH_PROVIDER_TIMEOUT = env_int("SEARCH_PROVIDER_TIMEOUT", 15)
SEARCH_PROVIDER_MAX_ATTEMPTS = env_int("SEARCH_PROVIDER_MAX_ATTEMPTS", 3)
SEARCH_PROVIDER_BACKOFF_SECONDS = env_int("SEARCH_PROVIDER_BACKOFF_SECONDS", 2)
SEARCH_CACHE_TTL = env_int("SEARCH_CACHE_TTL", 900)
SEARCH_STALE_AFTER_HOURS = env_int("SEARCH_STALE_AFTER_HOURS", 24)

CELERY_BROKER_URL = REDIS_URL or "memory://"
CELERY_RESULT_BACKEND = None  # o estado das pesquisas fica no PostgreSQL (SearchJob)
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_SOFT_TIME_LIMIT = env_int("CELERY_TASK_SOFT_TIME_LIMIT", 120)
CELERY_TASK_TIME_LIMIT = env_int("CELERY_TASK_TIME_LIMIT", 180)
CELERY_TIMEZONE = TIME_ZONE

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": env("DJANGO_LOG_LEVEL", "INFO")},
}
