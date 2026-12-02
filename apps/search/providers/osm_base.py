"""
Base dos provedores do OpenStreetMap (Nominatim para localizar o destino + Overpass para os locais).

Gratuito e sem chave, mas com regras de uso justo: User-Agent identificado (OSM_CONTACT), intervalo
mínimo entre chamadas e cache longo (24 h). O OSM não tem avaliações nem preços, então esses campos
ficam vazios (nunca inventados). Dados © colaboradores do OpenStreetMap, licença ODbL.
Para uso em escala, aponte OVERPASS_URL para uma instância própria ou comercial.
"""

from decimal import Decimal

from django.conf import settings

from ..images.wikimedia import category_from_tags, commons_photo
from ..services.geocoding import geocode, osm_user_agent
from ..services import place_photos
from .base import OfferData, ProviderError, TemporaryProviderError
from .http import HttpProvider

OSM_LABEL = "OpenStreetMap (© colaboradores, ODbL)"
RICH_TAGS = ("website", "wikidata", "wikipedia", "opening_hours", "phone", "cuisine", "wikimedia_commons", "image")


class OsmProvider(HttpProvider):
    label = OSM_LABEL
    quota_name = "overpass"
    credential_settings = ("OSM_CONTACT",)
    cache_ttl = 24 * 3600
    min_interval = 1

    selectors = ()  # filtros Overpass, ex.: '["amenity"="restaurant"]'
    radius_m = 6000
    fetch_limit = 150  # máximo de elementos lidos do Overpass
    result_limit = 25  # máximo devolvido, priorizando os locais mais bem documentados

    def search(self, query, categories, timeout):
        self.require_configured()
        place = geocode(query.destination)
        if place is None:
            raise ProviderError("Destino não encontrado no OpenStreetMap.")
        elements = self.fetch_elements(place, timeout)
        named = [e for e in elements if e.get("tags", {}).get("name")]
        named.sort(key=lambda e: -self.richness(e["tags"]))
        results = []
        for element in named[: self.result_limit]:
            offer = self.to_offer(element, query)
            if offer is not None:
                results.append(offer)
        place_photos.enrich(results)
        return results

    def ping(self, timeout):
        self.require_configured()
        self.overpass("ping", "[out:json][timeout:5];node(1);out ids;", timeout, attempts=1)

    def overpass(self, operation, query, timeout, attempts):
        """Consulta o Overpass; se um servidor estiver fora do ar, tenta o próximo da lista OVERPASS_URL."""
        last = None
        for url in settings.OVERPASS_URLS:
            try:
                return self.post_json(
                    operation, url, data={"data": query}, headers={"User-Agent": osm_user_agent()},
                    timeout=timeout, attempts=attempts,
                )
            except TemporaryProviderError as exc:
                last = exc
        raise last

    def fetch_elements(self, place, timeout):
        around = f"(around:{self.radius_m},{place.latitude},{place.longitude})"
        body = "".join(f"nwr{selector}{around};" for selector in self.selectors)
        overpass = f"[out:json][timeout:25];({body});out center tags {self.fetch_limit};"
        data = self.overpass("overpass", overpass, timeout, attempts=2)
        return data.get("elements", []) if isinstance(data, dict) else []

    @staticmethod
    def richness(tags):
        return sum(1 for key in RICH_TAGS if key in tags) + (3 if "wikidata" in tags or "wikipedia" in tags else 0)

    def to_offer(self, element, query):
        raise NotImplementedError

    # --- utilitários de conversão -------------------------------------------------

    @staticmethod
    def coordinates(element):
        point = element if "lat" in element else element.get("center", {})
        if "lat" not in point or "lon" not in point:
            return None, None
        return Decimal(str(point["lat"])).quantize(Decimal("0.000001")), Decimal(str(point["lon"])).quantize(Decimal("0.000001"))

    @staticmethod
    def address(tags):
        street = " ".join(filter(None, [tags.get("addr:street"), tags.get("addr:housenumber")]))
        area = tags.get("addr:suburb") or tags.get("addr:neighbourhood") or tags.get("addr:city", "")
        return ", ".join(filter(None, [street, area]))[:255]

    def base_fields(self, element, query, category, kind):
        tags = element["tags"]
        lat, lon = self.coordinates(element)
        fields = dict(
            category=category,
            kind=kind,
            title=tags["name"],
            data_kind="real",
            address=self.address(tags),
            latitude=lat,
            longitude=lon,
            booking_url=tags.get("website") or tags.get("contact:website", ""),
            external_id=f"{element.get('type', 'node')}/{element['id']}",
            extra={"osm_url": f"https://www.openstreetmap.org/{element.get('type', 'node')}/{element['id']}"},
        )
        if tags.get("opening_hours"):
            fields["extra"]["opening_hours"] = tags["opening_hours"][:200]
        photo = commons_photo(tags)
        fields["extra"]["photos"] = [photo] if photo else []
        if photo:
            fields["image_url"] = photo["url"]
        category = category_from_tags(tags)
        if category:
            fields["extra"]["commons_category"] = category
        return OfferData(**fields)
