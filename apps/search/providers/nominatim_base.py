"""
Busca de lugares pelo Nominatim (OpenStreetMap): alternativa GRATUITA e sem cartão ao Google Places.

Usa as "frases especiais" do Nominatim ("restaurant in Belo Horizonte", "museum in ..."), que devolvem lugares
reais da categoria, com dados extras (site, horário, foto do Commons) quando existem. Sem nota e sem preço, como todo
dado do OpenStreetMap. Reaproveita a conversão dos provedores Overpass (OsmProvider.to_offer).

Regras de uso do serviço público (https://operations.osmfoundation.org/policies/nominatim/): no máximo 1 requisição
por segundo para o app todo, User-Agent identificado (OSM_CONTACT), sem autocompletar e cache dos resultados. Serve
bem para um app pequeno ou em testes; em escala, use um Nominatim próprio (NOMINATIM_URL) ou o Google Places.

Provedor de RESERVA (is_fallback): só roda se nenhum provedor real principal (ex.: Google) cobrir o mesmo serviço.
"""

from django.conf import settings

from ..services import geocoding, place_photos
from .base import TemporaryProviderError


class NominatimSource:
    """Mistura que troca a origem dos dados de um provedor OsmProvider: Nominatim em vez de Overpass."""

    quota_name = "nominatim"
    is_fallback = True
    cache_ttl = 24 * 3600
    cache_keys = ("destination", "start_date", "accommodation_type")
    min_interval = 1
    per_phrase = 20  # resultados por consulta (máximo do Nominatim: 40)
    phrases = ()  # frases especiais em inglês, ex.: "restaurant"
    allowed = {}  # chave OSM -> valores aceitos ("*" = qualquer), para descartar resultados fora da categoria

    def phrases_for(self, query):
        return self.phrases

    def ping(self, timeout):
        geocoding.ping(timeout)

    def search(self, query, categories, timeout):
        self.require_configured()
        elements, seen, failure = [], set(), None
        for phrase in self.phrases_for(query):
            try:
                data = self.get_json(
                    "search", f"{settings.NOMINATIM_URL}/search", timeout=timeout, attempts=2,
                    params={
                        "q": f"{phrase} in {query.destination}", "format": "jsonv2", "limit": self.per_phrase,
                        "countrycodes": "br", "accept-language": "pt-BR", "extratags": 1, "addressdetails": 1,
                    },
                    headers={"User-Agent": geocoding.osm_user_agent()},
                )
            except TemporaryProviderError as exc:
                failure = exc  # uma frase fora do ar não derruba as demais
                continue
            for item in data if isinstance(data, list) else []:
                key = (item.get("osm_type"), item.get("osm_id"))
                if key not in seen and item.get("name") and self.is_allowed(item):
                    seen.add(key)
                    elements.append(self.to_element(item))
        if not elements and failure is not None:
            raise failure
        elements.sort(key=lambda e: -self.richness(e["tags"]))
        offers = (self.to_offer(element, query) for element in elements[: self.result_limit])
        results = [offer for offer in offers if offer is not None]
        place_photos.enrich(results)
        return results

    def is_allowed(self, item):
        values = self.allowed.get(item.get("category"))
        return values == "*" or (values is not None and item.get("type") in values)

    @staticmethod
    def to_element(item):
        """Resultado do Nominatim -> formato de elemento do OSM que OsmProvider.to_offer já entende."""
        address = item.get("address") or {}
        tags = {**(item.get("extratags") or {}), "name": item["name"], item["category"]: item["type"]}
        for key, value in (
            ("addr:street", address.get("road")),
            ("addr:housenumber", address.get("house_number")),
            ("addr:suburb", address.get("suburb") or address.get("neighbourhood") or address.get("city_district")),
        ):
            if value:
                tags[key] = value
        return {"type": item.get("osm_type", "node"), "id": item["osm_id"], "lat": item["lat"], "lon": item["lon"], "tags": tags}

