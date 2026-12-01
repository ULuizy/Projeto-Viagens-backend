"""
Geocodificação de destinos com o Nominatim (OpenStreetMap).

Política do serviço público: no máximo 1 requisição por segundo para todo o app, User-Agent que
identifique o aplicativo e proibição de autocompletar enquanto o usuário digita. Por isso a consulta
só acontece ao pesquisar uma viagem, respeita o intervalo mínimo e o resultado fica em cache por
30 dias (cidades não mudam de lugar). Dados © colaboradores do OpenStreetMap (ODbL).
"""

import hashlib
from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache

from ..providers.base import ProviderError
from . import http

CACHE_DAYS = 30
NOT_FOUND = "not-found"


@dataclass(frozen=True)
class GeoPlace:
    name: str
    latitude: float
    longitude: float


def osm_user_agent():
    return f"TripRoteiro/1.0 ({settings.OSM_CONTACT})"


def geocode(query, country_codes="br"):
    """Primeiro resultado do Nominatim para o texto (cidade/destino), ou None se não existir."""
    if not settings.OSM_CONTACT:
        raise ProviderError("Fonte sem credenciais configuradas.")
    key = "geocode:v1:" + hashlib.sha256(f"{country_codes}|{query.strip().lower()}".encode()).hexdigest()
    cached = cache.get(key)
    if cached:
        return None if cached == NOT_FOUND else GeoPlace(*cached)
    results = http.request_json(
        "nominatim", "search", "GET", f"{settings.NOMINATIM_URL}/search",
        params={"q": query, "format": "jsonv2", "limit": 1, "countrycodes": country_codes, "accept-language": "pt-BR"},
        headers={"User-Agent": osm_user_agent()},
        min_interval=1,
        attempts=2,
    )
    if not isinstance(results, list) or not results:
        cache.set(key, NOT_FOUND, timeout=24 * 3600)
        return None
    top = results[0]
    place = GeoPlace(top.get("display_name", query).split(",")[0], float(top["lat"]), float(top["lon"]))
    cache.set(key, (place.name, place.latitude, place.longitude), timeout=CACHE_DAYS * 24 * 3600)
    return place


def ping(timeout):
    """Teste de conexão do admin: uma busca simples, sem usar o cache."""
    if not settings.OSM_CONTACT:
        raise ProviderError("Fonte sem credenciais configuradas.")
    http.request_json(
        "nominatim", "ping", "GET", f"{settings.NOMINATIM_URL}/search",
        params={"q": "Salvador", "format": "jsonv2", "limit": 1},
        headers={"User-Agent": osm_user_agent()}, min_interval=1, attempts=1, timeout=timeout,
    )
