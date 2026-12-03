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
    "apps.affiliates",
    "apps.billing",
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

# --- Arquivos enviados (fotos de perfil) ------------------------------------
# local (padrão, desenvolvimento): disco em MEDIA_ROOT. s3 (produção): S3, Cloudflare R2, MinIO etc., com CDN opcional.
# A API fica sem estado: várias réplicas compartilham o mesmo bucket. Credenciais só por variáveis de ambiente.
MEDIA_STORAGE = env("MEDIA_STORAGE", "local")
MEDIA_ROOT = Path(env("MEDIA_ROOT", str(BASE_DIR / "media")))
MEDIA_URL = "/media/"
if MEDIA_STORAGE not in ("local", "s3"):
    raise ValueError("MEDIA_STORAGE deve ser 'local' ou 's3'.")
_default_storage = {"BACKEND": "django.core.files.storage.FileSystemStorage"}
if MEDIA_STORAGE == "s3":
    if not env("AWS_STORAGE_BUCKET_NAME"):
        raise ValueError("MEDIA_STORAGE=s3 exige AWS_STORAGE_BUCKET_NAME.")
    _default_storage = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": env("AWS_STORAGE_BUCKET_NAME"),
            "region_name": env("AWS_S3_REGION_NAME") or None,
            "endpoint_url": env("AWS_S3_ENDPOINT_URL") or None,  # R2/MinIO; vazio = AWS
            "access_key": env("AWS_ACCESS_KEY_ID") or None,  # vazio = credenciais do ambiente/IAM
            "secret_key": env("AWS_SECRET_ACCESS_KEY") or None,
            "custom_domain": env("MEDIA_CDN_DOMAIN") or None,  # ex.: cdn.seudominio.com.br
            "querystring_auth": False,  # URL pública estável (fotos têm hash no nome e são imutáveis)
            "default_acl": None,
            "file_overwrite": False,
            "object_parameters": {"CacheControl": "public, max-age=31536000, immutable"},
        },
    }
STORAGES = {
    "default": _default_storage,
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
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
        "billing": "60/hour",  # abrir pagamento, portal e confirmar retorno
        "email": "5/hour",  # envio de e-mails (nova senha, confirmação)
        "shared": "60/minute",  # roteiros compartilhados (público)
        "auth": "10/minute",  # login e cadastro (freia tentativas de senha)
        "auth_nonce": "30/minute",  # código de uso único do login com Google
        "auth_refresh": "60/minute",  # renovação: acontece a cada abertura/recarga do app
        "search": "20/minute",
        "avatar": "10/minute",  # envio/remoção de foto de perfil (reprocessa a imagem)
        "photo": "120/minute",  # fotos de fornecedores (cada uma pode custar uma chamada)
        "routes": "60/minute",
        "deals": "30/hour",  # comparação de preços de uma hospedagem (cada uma consulta a fonte)
        "ai": "10/hour",  # assistente de IA (cada chamada custa tokens)
        "go": "60/minute",  # saída para parceiros de afiliados (registra o clique)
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

# Login com Google: client IDs OAuth aceitos como destinatário (`aud`) do ID token. O primeiro é o do tipo "Aplicativo da
# Web" (usado no site e no Android); acrescente o do iOS se houver. Vazio = login com Google desligado. Não há segredo.
GOOGLE_OAUTH_CLIENT_IDS = env_list("GOOGLE_OAUTH_CLIENT_IDS")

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
        "PlanEnum": "apps.accounts.models.User.Plan",
        "PaidPlanEnum": "apps.billing.serializers.PAID_PLAN_CHOICES",
    },
}

# --- Pesquisa e Celery ---------------------------------------------------------

# Provedores habilitados, em ordem: apelidos do catálogo (apps/search/providers/catalog.py) ou caminhos
# de classe, separados por vírgula. Provedores reais sem credenciais são ignorados e os de demonstração
# só atendem os serviços que nenhum provedor real ativo cobre. Remova um item para desativar o fornecedor.
# nominatim_* (OpenStreetMap, grátis) é reserva do Google: só roda enquanto o Google não estiver ativo.
# osm_* (Overpass) está PREPARADO mas desligado por padrão: o Overpass público recusa uso automatizado. Ligue-o ao
# ter um servidor próprio (OVERPASS_URL); veja o README.
SEARCH_PROVIDERS = env_list(
    "SEARCH_PROVIDERS",
    "google_places_restaurants,google_places_attractions,google_places_accommodations,"
    "nominatim_restaurants,nominatim_attractions,nominatim_accommodations,"
    "serpapi_flights,serpapi_hotels,"
    "booking_accommodations,busbud_buses,clickbus_buses,buson_buses,"
    "demo_flights,demo_buses,demo_accommodations,demo_restaurants,demo_attractions",
)

# Fotos pagas (Google) carregadas direto nas listas, por categoria. As demais só quando o usuário abre os detalhes.
LIST_PAID_PHOTOS = env_int("LIST_PAID_PHOTOS", 3)

# E-mail (recuperação de senha e confirmação). Sem EMAIL_HOST, os e-mails só aparecem no console em desenvolvimento.
EMAIL_HOST = env("EMAIL_HOST", "")
EMAIL_PORT = env_int("EMAIL_PORT", 587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_TIMEOUT = 15
EMAIL_BACKEND = "django.core.mail.backends." + ("smtp.EmailBackend" if EMAIL_HOST else "console.EmailBackend")
EMAIL_ENABLED = bool(EMAIL_HOST)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "TripRoteiro <nao-responda@localhost>")
# Endereço público do frontend: usado nos links enviados por e-mail e nos roteiros compartilhados.
FRONTEND_URL = env("FRONTEND_URL", "http://localhost:3010").rstrip("/")
PASSWORD_RESET_TIMEOUT = 3600  # segundos de validade do link de nova senha
# True: só quem confirmou o e-mail faz pesquisas (protege o custo das APIs contra contas falsas).
EMAIL_VERIFICATION_REQUIRED = env_bool("EMAIL_VERIFICATION_REQUIRED", False)

# Serviços cuja demonstração some assim que houver QUALQUER fonte real ativa, para não misturar preços fictícios
# com reais. Ônibus não tem fonte real sem contrato: o usuário informa a passagem que encontrou. Vazio = mostrar.
HIDE_DEMO_WHEN_REAL = [s.strip() for s in env("HIDE_DEMO_WHEN_REAL", "bus").split(",") if s.strip()]

# Credenciais e opções dos fornecedores. Só existem no backend, lidas do ambiente (.env), nunca versionadas.
GOOGLE_MAPS_API_KEY = env("GOOGLE_MAPS_API_KEY")  # Places API (New), Routes API e Geocoding API
# Geocodificação de destinos: "google" (Geocoding API; exige GOOGLE_MAPS_API_KEY) ou "nominatim" (OpenStreetMap, grátis).
# Vazio = Google quando houver chave, senão Nominatim.
GEOCODING_PROVIDER = env("GEOCODING_PROVIDER", "")
# OpenAI: personalização do roteiro com IA. Chave só no backend; sem chave, o recurso fica indisponível (HTTP 503).
OPENAI_API_KEY = env("OPENAI_API_KEY")
OPENAI_MODEL = env("OPENAI_MODEL", "gpt-4o-mini")
OPENAI_URL = env("OPENAI_URL", "https://api.openai.com/v1")
OPENAI_TIMEOUT = env_int("OPENAI_TIMEOUT", 45)
# Campos pedidos ao Google: define o SKU cobrado. Pro = sem avaliações; Enterprise = com avaliações e faixa de preço.
GOOGLE_PLACES_TIER = env("GOOGLE_PLACES_TIER", "enterprise")  # "pro" ou "enterprise"
# Atrações em Enterprise trazem nota, horários e site (usados no filtro e nos conflitos do roteiro). "pro" é mais
# barato e sem esses campos. "pro" em GOOGLE_PLACES_TIER vale para tudo.
GOOGLE_PLACES_ATTRACTIONS_TIER = env("GOOGLE_PLACES_ATTRACTIONS_TIER", "enterprise")

# Cotas por plano para o que consome APIs pagas, "ação=limite,..." (search, deals = comparações e páginas extras, ai).
# Gratuito e agência renovam no dia 1º; o Passe vale por PASS_DAYS. Ação sem limite configurado é livre.
def _plan_limits(variable, default):
    pairs = (item.partition("=") for item in env_list(variable, default))
    return {name.strip(): int(limit) for name, _, limit in pairs if limit.strip().isdigit()}


PLAN_LIMITS = {
    "free": _plan_limits("FREE_PLAN_LIMITS", "search=3,deals=3,ai=2"),
    "pass": _plan_limits("PASS_PLAN_LIMITS", "search=10,deals=15,ai=20"),
    "agency": _plan_limits("AGENCY_PLAN_LIMITS", "search=80,deals=80,ai=80"),
}
PASS_DAYS = env_int("PASS_DAYS", 90)
# Categorias que só são pesquisadas quando o usuário abre (sem gastar outra pesquisa). Vazio = tudo de uma vez.
SEARCH_ON_DEMAND_CATEGORIES = env_list("SEARCH_ON_DEMAND_CATEGORIES", "restaurant,attraction")
# Cobrança (Stripe). Em desenvolvimento use a área restrita (sandbox): chaves sk_test_. Chave de produção (sk_live_)
# só é aceita com STRIPE_ALLOW_LIVE=True. Segredos só no ambiente.
STRIPE_SECRET_KEY = env("STRIPE_SECRET_KEY")
# Segredo(s) do webhook (whsec_...); dois separados por vírgula durante a troca.
STRIPE_WEBHOOK_SECRETS = env_list("STRIPE_WEBHOOK_SECRET", "")
STRIPE_ALLOW_LIVE = env_bool("STRIPE_ALLOW_LIVE", False)
STRIPE_API_VERSION = env("STRIPE_API_VERSION", "2026-11-18.endive")
STRIPE_API_URL = env("STRIPE_API_URL", "https://api.stripe.com")
STRIPE_TIMEOUT = env_int("STRIPE_TIMEOUT", 20)
# Moedas à venda; a primeira é a principal.
BILLING_CURRENCIES = [c.lower() for c in env_list("BILLING_CURRENCIES", "brl,usd,eur")]
# Preços em centavos por moeda: Passe (pagamento único) e Agência (por mês).
PLAN_PRICES = {
    "pass": _plan_limits("PASS_PRICES", "brl=2990,usd=599,eur=549"),
    "agency": _plan_limits("AGENCY_PRICES", "brl=24900,usd=4900,eur=4500"),
}
BILLING_GRACE_DAYS = env_int("BILLING_GRACE_DAYS", 3)  # tolerância após o fim do período ou cobrança recusada
BILLING_NATIVE_CHECKOUT = env_bool("BILLING_NATIVE_CHECKOUT", False)  # venda dentro do app: confira as regras das lojas

# Depois de a fonte recusar a credencial (401/403), não a consulta de novo por este tempo (segundos).
PROVIDER_AUTH_BLOCK_SECONDS = env_int("PROVIDER_AUTH_BLOCK_SECONDS", 600)
OSM_CONTACT = env("OSM_CONTACT")  # e-mail ou URL do responsável: exigido pela política do Nominatim (User-Agent)
NOMINATIM_URL = env("NOMINATIM_URL", "https://nominatim.openstreetmap.org")
# Um ou mais servidores Overpass, separados por vírgula: se um falhar, tenta o próximo. O público é instável sob carga.
OVERPASS_URLS = env_list("OVERPASS_URL", "https://overpass-api.de/api/interpreter")
OSRM_URL = env("OSRM_URL")  # ex.: https://router.project-osrm.org (servidor de demonstração, uso leve)
SERPAPI_API_KEY = env("SERPAPI_API_KEY")
SEARCH_HOTEL_MAX_PAGES = env_int("SEARCH_HOTEL_MAX_PAGES", 5)  # páginas de hospedagens por pesquisa (~20 cada)
BOOKING_API_KEY = env("BOOKING_API_KEY")  # Demand API: exige contrato de Managed Affiliate Partner
BOOKING_AFFILIATE_ID = env("BOOKING_AFFILIATE_ID")
BUSBUD_TOKEN = env("BUSBUD_TOKEN")
CLICKBUS_API_KEY = env("CLICKBUS_API_KEY")
BUSON_API_KEY = env("BUSON_API_KEY")

# Perfil de uso das APIs pagas. "test" (padrão): limites baixos, para ficar dentro das cotas gratuitas mensais
# (30 chamadas/dia x 30 dias = 900). "production": limites de operação real. Valores explícitos em
# PROVIDER_DAILY_LIMITS sempre prevalecem. O perfil só define limites: a chave e o resto vêm do .env.
PROVIDER_PROFILE = env("PROVIDER_PROFILE", "test")
_PROFILE_LIMITS = {
    "test": "google_places=30,google_places_photos=30,google_routes=30,google_geocoding=30,openai=30,serpapi=50,nominatim=1000,wikimedia_commons=500",
    "production": "google_places=300,google_places_photos=1500,google_routes=300,google_geocoding=300,openai=500,serpapi=200,nominatim=5000,wikimedia_commons=5000",
}
if PROVIDER_PROFILE not in _PROFILE_LIMITS:
    raise ValueError("PROVIDER_PROFILE deve ser 'test' ou 'production'.")
# Controle de custo: máximo de chamadas por dia por fornecedor, "nome=limite,...". Sem limite = ilimitado.
PROVIDER_DAILY_LIMITS = {
    name.strip(): int(limit)
    for name, _, limit in (item.partition("=") for item in env_list("PROVIDER_DAILY_LIMITS", _PROFILE_LIMITS[PROVIDER_PROFILE]))
    if limit.strip().isdigit()
}
# Fotos por lugar (galeria). Google: cada foto exibida é uma consulta faturável, com cota própria.
PLACE_PHOTOS_MAX = env_int("PLACE_PHOTOS_MAX", 3)
WIKIMEDIA_PHOTOS = env_bool("WIKIMEDIA_PHOTOS", True)  # completa fotos dos lugares do OSM com o Wikimedia Commons (grátis)
WIKIMEDIA_LOOKUPS_PER_SEARCH = env_int("WIKIMEDIA_LOOKUPS_PER_SEARCH", 20)  # lugares consultados por pesquisa
PROVIDER_PHOTO_URL_TTL = env_int("PROVIDER_PHOTO_URL_TTL", 6 * 3600)  # validade do link assinado das fotos
ROUTING_PROVIDERS = env_list("ROUTING_PROVIDERS", "google_routes,osrm")
ITINERARY_ROUTING = env_bool("ITINERARY_ROUTING", False)  # usa rotas reais (e não estimativa) ao montar roteiros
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


# --- Afiliados (apps/affiliates) ------------------------------------------------
# Parceiros ligados, separados por vírgula (hoje: hoteis_com). Vazio = nenhum botão de reserva de parceiro.
AFFILIATE_PARTNERS = env_list("AFFILIATE_PARTNERS", "")
# Os links da Hoteis.com são gerados nas ferramentas oficiais e cadastrados no admin (AffiliateLink); o programa não
# autoriza montar nem alterar links por código.
# Mostra ao lado do botão a diária que o Google Hotels informou para o parceiro, só em link que leve à hospedagem
# (nenhum parceiro atual). Mantenha False.
AFFILIATE_SHOW_PRICES = env_bool("AFFILIATE_SHOW_PRICES", False)
AFFILIATE_LINK_TTL = env_int("AFFILIATE_LINK_TTL", 6 * 3600)  # validade do link assinado de saída
