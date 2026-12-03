"""Desenvolvimento local e testes."""

import sys

from .base import *  # noqa: F403
from .base import REDIS_URL, SIMPLE_JWT, JWT_REFRESH_COOKIE

# Testes nunca usam serviços externos: tarefas síncronas e cache em memória,
# mesmo quando REDIS_URL está definido (ex.: dentro do Docker Compose).
TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"

DEBUG = True
SECRET_KEY = SECRET_KEY or "dev-insecure-key-only-for-local"  # noqa: F405
SIMPLE_JWT["SIGNING_KEY"] = SECRET_KEY

# Em http://localhost o cookie não pode exigir HTTPS.
if JWT_REFRESH_COOKIE["samesite"].lower() != "none":
    JWT_REFRESH_COOKIE["secure"] = False

# Sem Redis configurado (ou em testes), as tarefas rodam de forma síncrona e o cache fica em memória.
if not REDIS_URL or TESTING:
    CELERY_TASK_ALWAYS_EAGER = True
    CELERY_TASK_EAGER_PROPAGATES = True
    CELERY_BROKER_URL = "memory://"
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

EMAIL_ENABLED = True  # sem EMAIL_HOST, o e-mail aparece no console
