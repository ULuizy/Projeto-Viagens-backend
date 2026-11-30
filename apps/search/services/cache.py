"""
Cache (Redis) dos resultados de cada provedor.

A chave considera apenas os parâmetros da consulta (rotas, datas, viajantes e
preferências), nunca dados do usuário, então o mesmo resultado público pode ser
reaproveitado entre usuários sem misturar dados privados. A data original da
consulta é preservada para sinalizar resultados desatualizados.
"""

import hashlib
import json
import logging

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

KEY_VERSION = "v1"


def cache_key(provider, query, categories):
    payload = {**query.cache_fields(), "categories": sorted(categories)}
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return f"search:{KEY_VERSION}:{provider.name}:{digest}"


def get_cached(key):
    """Retorna (retrieved_at, items) ou None. Falhas do Redis não interrompem a pesquisa."""
    try:
        return cache.get(key)
    except Exception:  # noqa: BLE001 - cache é opcional
        logger.warning("Cache indisponível ao ler %s", key, exc_info=True)
        return None


def set_cached(key, retrieved_at, items):
    if settings.SEARCH_CACHE_TTL <= 0:
        return
    try:
        cache.set(key, (retrieved_at, items), timeout=settings.SEARCH_CACHE_TTL)
    except Exception:  # noqa: BLE001
        logger.warning("Cache indisponível ao gravar %s", key, exc_info=True)
