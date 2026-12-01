"""
Distância e tempo de deslocamento entre dois pontos.

Tenta os provedores de ROUTING_PROVIDERS na ordem (cada um com cota, log e cache próprios). Se nenhum estiver
configurado ou todos falharem, devolve uma estimativa em linha reta, claramente sinalizada (estimated=True),
para o roteiro nunca ficar sem deslocamento.
"""

import hashlib
import logging
import math
from functools import lru_cache

from django.conf import settings
from django.core.cache import cache
from django.utils.module_loading import import_string

from ..providers.base import ProviderError
from ..providers.routes.base import MODES, RouteResult

logger = logging.getLogger(__name__)

CATALOG = {
    "google_routes": "apps.search.providers.routes.google_routes.GoogleRoutesProvider",
    "osrm": "apps.search.providers.routes.osrm.OsrmProvider",
}
SPEED_KMH = {"drive": 30, "walk": 4.5}  # médias urbanas da estimativa (trânsito e paradas incluídos)
DETOUR_FACTOR = 1.3  # ruas não são retas


@lru_cache
def _providers(entries):
    return tuple(import_string(CATALOG.get(entry, entry))() for entry in entries)


def active_providers():
    return [p for p in _providers(tuple(settings.ROUTING_PROVIDERS)) if p.is_configured()]


def straight_line_m(origin, destination):
    lat1, lon1, lat2, lon2 = map(math.radians, (*map(float, origin), *map(float, destination)))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371000 * 2 * math.asin(math.sqrt(h))


def estimate(origin, destination, mode):
    distance = straight_line_m(origin, destination) * DETOUR_FACTOR
    seconds = distance / 1000 / SPEED_KMH[mode] * 3600
    return RouteResult(round(distance), round(seconds), "estimate", estimated=True)


def _key(provider, origin, destination, mode):
    raw = f"{provider.name}|{mode}|{float(origin[0]):.4f},{float(origin[1]):.4f}|{float(destination[0]):.4f},{float(destination[1]):.4f}"
    return "route:v1:" + hashlib.sha256(raw.encode()).hexdigest()


def get_route(origin, destination, mode="drive"):
    """origin/destination = (latitude, longitude). Nunca lança: cai na estimativa em linha reta."""
    if mode not in MODES:
        raise ValueError(f"modo inválido: {mode}")
    for provider in active_providers():
        key = _key(provider, origin, destination, mode)
        cached = cache.get(key) if provider.cache_ttl else None
        if cached:
            return RouteResult(*cached)
        try:
            result = provider.compute(origin, destination, mode, timeout=min(settings.SEARCH_PROVIDER_TIMEOUT, 8))
        except (ProviderError, ValueError, KeyError, TypeError) as exc:
            logger.warning("Rota indisponível em %s: %s", provider.name, exc)
            continue
        if provider.cache_ttl:
            cache.set(key, (result.distance_m, result.duration_s, result.provider, False), timeout=provider.cache_ttl)
        return result
    return estimate(origin, destination, mode)
