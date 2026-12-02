"""
Base dos provedores do Google Places API (New) — Text Search.

Custo: o SKU cobrado depende dos campos pedidos (field mask). GOOGLE_PLACES_TIER=pro evita campos
Enterprise (avaliações, faixa de preço, site, horários); "enterprise" os inclui. Confira as franquias
gratuitas e preços vigentes em https://developers.google.com/maps/billing-and-pricing/pricing

Termos (https://developers.google.com/maps/documentation/places/web-service/policies):
- Só o place_id pode ser guardado sem limite. Por isso cache_ttl=0 (sem cache) e retention_days=30.
- Fotos exigem exibir a atribuição do autor; a chave nunca vai ao navegador: as fotos são entregues
  por /api/v1/offers/{id}/photo/ (imagens/google_places.py).
"""

import re
from decimal import Decimal

from django.conf import settings

from .base import OfferData
from .http import HttpProvider

SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
LABEL = "Google Maps (Places)"

PRO_FIELDS = (
    "places.id,places.displayName,places.formattedAddress,places.location,places.types,"
    "places.primaryTypeDisplayName,places.googleMapsUri,places.photos"
)
ENTERPRISE_FIELDS = PRO_FIELDS + ",places.rating,places.userRatingCount,places.priceRange,places.websiteUri,places.regularOpeningHours"

PHOTO_NAME = re.compile(r"^places/[\w-]+/photos/[\w-]+$")


def money(value):
    """{'currencyCode': 'BRL', 'units': '50', 'nanos': 0} -> (Decimal, moeda)."""
    if not value:
        return None, ""
    units = Decimal(str(value.get("units", 0) or 0)) + Decimal(value.get("nanos", 0) or 0) / Decimal(10**9)
    return units, value.get("currencyCode", "BRL")


def hours_for(hours, day):
    """(abre, fecha) do dia da visita a partir de regularOpeningHours.periods (Google: 0 = domingo)."""
    from datetime import time

    google_day = (day.weekday() + 1) % 7
    for period in (hours or {}).get("periods", []):
        opening, closing = period.get("open", {}), period.get("close")
        if opening.get("day") == google_day and closing and closing.get("day") == google_day:
            return time(opening.get("hour", 0), opening.get("minute", 0)), time(closing.get("hour", 0), closing.get("minute", 0))
    return None, None


class GooglePlacesProvider(HttpProvider):
    label = LABEL
    quota_name = "google_places"
    credential_settings = ("GOOGLE_MAPS_API_KEY",)
    cache_ttl = 0  # o Google não permite guardar o conteúdo (só o place_id)
    retention_days = 30
    result_limit = 20

    query_text = ""  # ex.: "restaurantes"
    included_type = ""  # tipo do Google que restringe a busca, ex.: "restaurant"

    def search(self, query, categories, timeout):
        self.require_configured()
        # A cobrança segue o campo mais caro pedido: um único campo Enterprise já muda a categoria da consulta.
        tier_fields = ENTERPRISE_FIELDS if self.tier() == "enterprise" else PRO_FIELDS
        body = {
            "textQuery": f"{self.query_text} em {query.destination}",
            "languageCode": "pt-BR",
            "regionCode": "BR",
            "pageSize": self.result_limit,
        }
        if self.included_type:
            body["includedType"] = self.included_type
        data = self.post_json(
            "text_search", SEARCH_URL, json=body, timeout=timeout,
            headers={"X-Goog-Api-Key": settings.GOOGLE_MAPS_API_KEY, "X-Goog-FieldMask": tier_fields},
        )
        offers = []
        for place in data.get("places", []) if isinstance(data, dict) else []:
            offer = self.to_offer(place, query)
            if offer is not None:
                offers.append(offer)
        return offers

    def tier(self):
        return settings.GOOGLE_PLACES_TIER

    def ping(self, timeout):
        self.require_configured()
        self.post_json(
            "ping", SEARCH_URL, json={"textQuery": "Salvador", "pageSize": 1}, timeout=timeout, attempts=1,
            headers={"X-Goog-Api-Key": settings.GOOGLE_MAPS_API_KEY, "X-Goog-FieldMask": "places.id"},
        )

    def to_offer(self, place, query):
        raise NotImplementedError

    def base_fields(self, place, category, kind):
        location = place.get("location") or {}
        extra = {"google_maps_url": place.get("googleMapsUri", "")}
        extra["photos"] = [
            {
                "source": "google_places",
                "ref": photo["name"],
                "credit": ((photo.get("authorAttributions") or [{}])[0].get("displayName") or "Google Maps")[:120],
                "credit_url": (photo.get("authorAttributions") or [{}])[0].get("uri", ""),
            }
            for photo in (place.get("photos") or [])
            if PHOTO_NAME.match(photo.get("name", ""))
        ][: settings.PLACE_PHOTOS_MAX]
        offer = OfferData(
            category=category,
            kind=kind,
            title=(place.get("displayName") or {}).get("text", ""),
            data_kind="real",
            external_id=place.get("id", ""),
            address=place.get("formattedAddress", "")[:255],
            latitude=Decimal(str(location["latitude"])).quantize(Decimal("0.000001")) if "latitude" in location else None,
            longitude=Decimal(str(location["longitude"])).quantize(Decimal("0.000001")) if "longitude" in location else None,
            rating=Decimal(str(place["rating"])).quantize(Decimal("0.01")) if place.get("rating") is not None else None,
            rating_count=place.get("userRatingCount"),
            booking_url=place.get("websiteUri") or place.get("googleMapsUri", ""),
            cuisine="",
            extra=extra,
        )
        return offer
