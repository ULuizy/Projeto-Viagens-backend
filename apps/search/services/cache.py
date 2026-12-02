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
    payload = {**query.cache_fields(provider.cache_keys), "categories": sorted(categories)}
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    return f"search:{KEY_VERSION}:{provider.name}:{digest}"


def get_cached(key):
    """Retorna (retrieved_at, items) ou None. Falhas do Redis não interrompem a pesquisa."""
    try:
        return cache.get(key)
    except Exception:  # noqa: BLE001 - cache é opcional
        logger.warning("Cache indisponível ao ler %s", key, exc_info=True)
        return None


def set_cached(key, retrieved_at, items, ttl=None):
    """ttl=None usa SEARCH_CACHE_TTL; 0 desliga o cache (fornecedores que proíbem guardar o conteúdo)."""
    ttl = settings.SEARCH_CACHE_TTL if ttl is None else ttl
    if ttl <= 0:
        return
    try:
        cache.set(key, (retrieved_at, items), timeout=ttl)
    except Exception:  # noqa: BLE001
        logger.warning("Cache indisponível ao gravar %s", key, exc_info=True)
