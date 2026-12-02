"""
Hospedagens do Google Hotels pela SerpApi (engine `google_hotels`).

Uma chamada por pesquisa (primeira página, ~20 propriedades); cada página seguinte (`next_page_token`) é outra
chamada, feita só quando o usuário pede mais. Cada oferta traz a menor diária e o total da estadia para os hóspedes
e as datas da viagem, avaliação, fotos e comodidades. A busca quase nunca traz o preço por site: a comparação vem da
consulta de detalhes da propriedade (`property_token`), outra chamada, feita sob demanda, com o preço e o link de cada
site (redirecionamentos do Google). Os anúncios (`ads[]`) são ignorados. Os botões dos parceiros de afiliados são
montados pelo módulo `apps.affiliates`.
"""

from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse

from django.conf import settings
from django.utils import timezone

from ...models import Offer
from ..base import OfferData, ProviderError
from ..http import HttpProvider

SEARCH_URL = "https://serpapi.com/search.json"
MAX_DEALS = 8
MAX_COMPARED_DEALS = 20
MAX_LINK_LENGTH = 4000  # os redirecionamentos do Google passam de 1.000 caracteres
MAX_AMENITIES = 12
QUERIES = {
    "any": "hotéis e pousadas",
    Offer.Kind.HOTEL: "hotéis",
    Offer.Kind.POUSADA: "pousadas",
    Offer.Kind.HOSTEL: "hostels",
    Offer.Kind.APARTMENT: "apartamentos para temporada",
}


def money(value):
    """Número do JSON em Decimal; None se ausente, inválido ou não positivo (preço desconhecido nunca vira zero)."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return None
    return amount if amount > 0 else None


def coordinate(value):
    """Latitude/longitude (podem ser negativas) com 6 casas, ou None."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        return Decimal(str(value)).quantize(Decimal("0.000001"))
    except InvalidOperation:
        return None


def https_url(value, limit=500):
    if not isinstance(value, str) or len(value) > limit:
        return ""
    try:
        parsed = urlparse(value)
    except ValueError:
        return ""
    return value if parsed.scheme == "https" and parsed.hostname and not parsed.username else ""


def kind_of(prop):
    text = f"{prop.get('type', '')} {prop.get('name', '')}".lower()
    if "vacation rental" in text or "apart" in text:
        return Offer.Kind.APARTMENT
    if "hostel" in text:
        return Offer.Kind.HOSTEL
    if "pousada" in text or "bed and breakfast" in text:
        return Offer.Kind.POUSADA
    return Offer.Kind.HOTEL


def photos_of(prop):
    photos = []
    for image in (prop.get("images") or [])[: settings.PLACE_PHOTOS_MAX]:
        if not isinstance(image, dict):
            continue
        url = https_url(image.get("original_image")) or https_url(image.get("thumbnail"))
        if url:
            photos.append({"source": "url", "url": url, "credit": "Google Hotels", "credit_url": ""})
    return photos


def deals_of(prop):
    """Preço de cada site de reservas (só os que informam a diária), do mais barato ao mais caro."""
    deals = []
    for entry in prop.get("prices") or []:
        if not isinstance(entry, dict):
            continue
        night = money((entry.get("rate_per_night") or {}).get("extracted_lowest"))
        source = str(entry.get("source") or "").strip()[:60]
        if night is None or not source:
            continue
        deals.append({
            "source": source, "rate_per_night": str(night),
            "free_cancellation": bool(entry.get("free_cancellation")),
        })
    deals.sort(key=lambda d: Decimal(d["rate_per_night"]))
    return deals[:MAX_DEALS]


def compared_deals(data):
    """
    Preço e link de cada site na consulta de detalhes, do mais barato ao mais caro. `prices[]` tem prioridade;
    `featured_prices[]` (links de anúncio do Google) só completa os sites que faltarem.
    """
    deals = {}
    for entry in [*(data.get("prices") or []), *(data.get("featured_prices") or [])]:
        if not isinstance(entry, dict):
            continue
        night = money((entry.get("rate_per_night") or {}).get("extracted_lowest"))
        source = str(entry.get("source") or "").strip()[:60]
        if night is None or not source or source.lower() in deals:
            continue
        deals[source.lower()] = {
            "source": source, "rate_per_night": str(night),
            "free_cancellation": bool(entry.get("free_cancellation")),
            "url": https_url(entry.get("link"), MAX_LINK_LENGTH),
        }
    return sorted(deals.values(), key=lambda d: Decimal(d["rate_per_night"]))[:MAX_COMPARED_DEALS]


class Page(list):
    """Ofertas de uma página, com o token da próxima (vazio na última)."""

    def __init__(self, items=(), next_page_token=""):
        super().__init__(items)
        self.next_page_token = next_page_token


class SerpApiHotelProvider(HttpProvider):
    name = "serpapi_hotels"
    label = "Google Hotels (SerpApi)"
    quota_name = "serpapi"
    categories = (Offer.Category.ACCOMMODATION,)
    services = ("accommodation",)
    credential_settings = ("SERPAPI_API_KEY",)
    cache_ttl = 1800
    cache_keys = ("destination", "start_date", "end_date", "travelers", "accommodation_type")
    affiliate = False  # o link de cada parceiro é montado em apps.affiliates, com identificação própria

    def ping(self, timeout):
        self.require_configured()
        self.get_json("ping", "https://serpapi.com/account.json", params={"api_key": settings.SERPAPI_API_KEY},
                      timeout=timeout, attempts=1)

    def search(self, query, categories, timeout):
        return self.search_page(query, "", timeout)

    def params(self, query):
        params = {
            "engine": "google_hotels", "api_key": settings.SERPAPI_API_KEY,
            "q": f"{QUERIES.get(query.accommodation_type, QUERIES['any'])} em {query.destination}",
            "check_in_date": query.start_date.isoformat(), "check_out_date": query.end_date.isoformat(),
            "adults": max(1, min(query.travelers, 20)), "currency": "BRL", "gl": "br", "hl": "pt-br",
        }
        if query.accommodation_type == Offer.Kind.APARTMENT:
            params["vacation_rentals"] = "true"
        return params

    def fetch(self, operation, params, timeout):
        self.require_configured()
        data = self.get_json(operation, SEARCH_URL, params=params, timeout=timeout)
        if not isinstance(data, dict) or data.get("error"):
            raise ProviderError("Não foi possível consultar as hospedagens nesta fonte.")
        return data

    def compare_prices(self, query, property_token, timeout):
        """Preço e link de cada site para uma propriedade (uma chamada)."""
        data = self.fetch("hotel_details", {**self.params(query), "property_token": property_token}, timeout)
        return compared_deals(data)

    def search_page(self, query, page_token, timeout):
        params = self.params(query)
        if page_token:
            params["next_page_token"] = page_token
        data = self.fetch("hotels", params, timeout)
        retrieved = timezone.localtime().strftime("%d/%m/%Y")
        results, seen = [], set()
        for prop in data.get("properties") or []:
            if not isinstance(prop, dict):
                continue
            offer = self.to_offer(prop, query, retrieved)
            if offer is None or offer.title.lower() in seen:
                continue
            seen.add(offer.title.lower())
            results.append(offer)
        token = (data.get("serpapi_pagination") or {}).get("next_page_token")
        return Page(results, str(token or ""))

    def to_offer(self, prop, query, retrieved):
        name = str(prop.get("name") or "").strip()
        kind = kind_of(prop)
        if not name or query.accommodation_type not in ("any", kind):
            return None
        night = money((prop.get("rate_per_night") or {}).get("extracted_lowest"))
        total = money((prop.get("total_rate") or {}).get("extracted_lowest"))
        coords = prop.get("gps_coordinates") or {}
        rating = money(prop.get("overall_rating"))
        reviews = prop.get("reviews")
        hotel_class = prop.get("extracted_hotel_class")
        photos = photos_of(prop)
        note = (
            f"Menor diária encontrada no Google Hotels em {retrieved} para {query.travelers} hóspede(s), de "
            f"{query.start_date:%d/%m} a {query.end_date:%d/%m}. Valor por quarto, não por pessoa; taxas e "
            "condições variam por site."
        ) if night else "Diária não informada pela fonte para estas datas."
        return OfferData(
            category=Offer.Category.ACCOMMODATION, kind=kind, title=name, data_kind="real",
            price=night, currency="BRL", price_unit=Offer.PriceUnit.PER_NIGHT, price_note=note,
            external_id=str(prop.get("property_token") or "")[:200],
            rating=min(rating, Decimal("5")) if rating else None,
            rating_count=reviews if isinstance(reviews, int) and reviews >= 0 else None,
            latitude=coordinate(coords.get("latitude")), longitude=coordinate(coords.get("longitude")),
            booking_url=https_url(prop.get("link")),
            image_url=photos[0]["url"] if photos else "",
            extra={
                "photos": photos, "deals": deals_of(prop), "stay_total": str(total) if total else "",
                "amenities": [str(a)[:60] for a in (prop.get("amenities") or [])][:MAX_AMENITIES],
                "hotel_class": hotel_class if isinstance(hotel_class, int) else None,
                "check_in_time": str(prop.get("check_in_time") or "")[:20],
                "check_out_time": str(prop.get("check_out_time") or "")[:20],
                "guests": query.travelers, "nights": query.nights,
            },
        )
