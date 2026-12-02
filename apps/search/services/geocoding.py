"""
Geocodificação de destinos: Google Geocoding API (quando há GOOGLE_MAPS_API_KEY) ou Nominatim (OpenStreetMap, grátis).

`GEOCODING_PROVIDER` força "google" ou "nominatim"; vazio = Google se houver chave, senão Nominatim. O resultado
(cidade, latitude, longitude) fica em cache por 30 dias, que é o máximo que os termos do Google permitem guardar
para coordenadas. Os dois provedores passam por `http.request_json` (timeout, retry, cota diária e log de consumo).

Política do Nominatim (serviço público): no máximo 1 requisição por segundo para todo o app, User-Agent que
identifique o aplicativo e proibição de autocompletar enquanto o usuário digita. Por isso a consulta
só acontece ao pesquisar uma viagem, respeita o intervalo mínimo e o resultado fica em cache por
30 dias (cidades não mudam de lugar). Dados © colaboradores do OpenStreetMap (ODbL).
"""

import hashlib
from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache

from ..providers.base import ProviderError, TemporaryProviderError
from . import http

CACHE_DAYS = 30
NOT_FOUND = "not-found"


@dataclass(frozen=True)
class GeoPlace:
    name: str
    latitude: float
    longitude: float


GOOGLE_URL = "https://maps.googleapis.com/maps/api/geocode/json"


def provider_name():
    """Provedor em uso: "google" ou "nominatim"."""
    chosen = (settings.GEOCODING_PROVIDER or "").lower()
    if chosen == "google" or (not chosen and settings.GOOGLE_MAPS_API_KEY):
        return "google"
    return "nominatim"


def is_configured():
    return bool(settings.GOOGLE_MAPS_API_KEY) if provider_name() == "google" else bool(settings.OSM_CONTACT)


def osm_user_agent():
    return f"TripRoteiro/1.0 ({settings.OSM_CONTACT})"


def _google_search(query, country_codes, timeout=None, attempts=2):
    """Geocoding API: HTTP 200 também traz erros no campo "status"; só o primeiro resultado é usado."""
    params = {"address": query, "language": "pt-BR", "key": settings.GOOGLE_MAPS_API_KEY}
    if country_codes:
        params["components"] = f"country:{country_codes.upper()}"
    data = http.request_json("google_geocoding", "geocode", "GET", GOOGLE_URL, params=params, timeout=timeout, attempts=attempts)
    status = data.get("status") if isinstance(data, dict) else None
    if status == "ZERO_RESULTS":
        return None
    if status == "OVER_QUERY_LIMIT":
        raise TemporaryProviderError("Fonte indisponível ou com limite de uso atingido.")
    if status == "REQUEST_DENIED":
        http.mark_refused("google_geocoding")
    if status != "OK":
        raise ProviderError("Credenciais da fonte inválidas ou sem permissão." if status == "REQUEST_DENIED" else "A fonte recusou a consulta.")
    top = data["results"][0]
    location = top["geometry"]["location"]
    components = top.get("address_components") or []
    name = next((c["long_name"] for c in components if "locality" in c.get("types", [])), None) or top.get("formatted_address", query).split(",")[0]
    return GeoPlace(name, float(location["lat"]), float(location["lng"]))


def _nominatim_search(query, country_codes, timeout=None, attempts=2):
    results = http.request_json(
        "nominatim", "search", "GET", f"{settings.NOMINATIM_URL}/search",
        params={"q": query, "format": "jsonv2", "limit": 1, "countrycodes": country_codes, "accept-language": "pt-BR"},
        headers={"User-Agent": osm_user_agent()},
        min_interval=1,
        attempts=attempts,
        timeout=timeout,
    )
    if not isinstance(results, list) or not results:
        return None
    top = results[0]
    return GeoPlace(top.get("display_name", query).split(",")[0], float(top["lat"]), float(top["lon"]))


def geocode(query, country_codes="br"):
    """Primeiro resultado para o texto (cidade/destino), ou None se não existir."""
    if not is_configured():
        raise ProviderError("Fonte sem credenciais configuradas.")
    provider = provider_name()
    key = f"geocode:v2:{provider}:" + hashlib.sha256(f"{country_codes}|{query.strip().lower()}".encode()).hexdigest()
    cached = cache.get(key)
    if cached:
        return None if cached == NOT_FOUND else GeoPlace(*cached)
    try:
        place = (_google_search if provider == "google" else _nominatim_search)(query, country_codes)
    except TemporaryProviderError:
        raise
    except ProviderError:
        # Google recusou (ex.: API não ativada): usa o Nominatim, salvo se o Google foi forçado.
        if provider != "google" or settings.GEOCODING_PROVIDER or not settings.OSM_CONTACT:
            raise
        place = _nominatim_search(query, country_codes)
    if place is None:
        cache.set(key, NOT_FOUND, timeout=24 * 3600)
        return None
    cache.set(key, (place.name, place.latitude, place.longitude), timeout=CACHE_DAYS * 24 * 3600)
    return place


def ping_google(timeout):
    """Teste do admin (Geocoding API): uma busca simples, sem usar o cache."""
    if not settings.GOOGLE_MAPS_API_KEY:
        raise ProviderError("Fonte sem credenciais configuradas.")
    _google_search("Salvador", "br", timeout=timeout, attempts=1)


def ping_nominatim(timeout):
    """Teste do admin (Nominatim): uma busca simples, sem usar o cache."""
    if not settings.OSM_CONTACT:
        raise ProviderError("Fonte sem credenciais configuradas.")
    _nominatim_search("Salvador", "br", timeout=timeout, attempts=1)
