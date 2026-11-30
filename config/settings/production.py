"""Produção: exige segredos, PostgreSQL e Redis configurados."""

from django.core.exceptions import ImproperlyConfigured

from common.env import env, env_bool, env_int

from .base import *  # noqa: F403
from .base import DATABASES, REDIS_URL, SECRET_KEY

if not SECRET_KEY:
    raise ImproperlyConfigured("Defina DJANGO_SECRET_KEY.")
if DATABASES["default"]["ENGINE"] != "django.db.backends.postgresql":
    raise ImproperlyConfigured("Defina POSTGRES_DB e as demais variáveis do PostgreSQL.")
if not REDIS_URL:
    raise ImproperlyConfigured("Defina REDIS_URL.")

DEBUG = False
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", True)
SECURE_HSTS_SECONDS = env_int("DJANGO_HSTS_SECONDS", 0)
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SECURE_REFERRER_POLICY = env("DJANGO_REFERRER_POLICY", "same-origin")
