"""Busca trechos de todas as companhias disponíveis no Google Flights pela SerpApi."""

from decimal import Decimal
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from ...models import Offer
from ..base import OfferData, ProviderError
from ..http import HttpProvider
from .airports import AIRPORTS, resolve_airport


def aware(value, airport):
    moment = parse_datetime(value) if value else None
    if not moment or timezone.is_aware(moment):
        return moment
    if airport in {"RBR", "CZS"}:
        zone = "America/Rio_Branco"
    elif airport in {"MAO", "TFF", "PIN", "BVB", "PVH", "CGB", "CGR"}:
        zone = "America/Manaus"
    elif airport == "FEN":
        zone = "America/Noronha"
    elif airport in {entry.airport for entry in AIRPORTS.values()} | {"CGH", "SDU"}:
        zone = "America/Sao_Paulo"
    else:
        return None
    return timezone.make_aware(moment, ZoneInfo(zone))


def airline_logos(item, flights):
    """Logo de cada companhia no itinerário; completa ausências pelo código IATA do voo."""
    logos = []
    for flight in flights:
        url = flight.get("airline_logo", "")
        if not isinstance(url, str) or len(url) > 500:
            continue
        try:
            parsed = urlparse(url)
            valid = parsed.scheme == "https" and parsed.hostname == "www.gstatic.com" and not parsed.username and not parsed.password
        except ValueError:
            valid = False
        if valid and url not in logos:
            logos.append(url)
    if not logos:
        url = item.get("airline_logo", "")
        try:
            parsed = urlparse(url)
            if parsed.scheme == "https" and parsed.hostname == "www.gstatic.com" and len(url) <= 500:
                logos.append(url)
        except (TypeError, ValueError):
            pass
    return logos


def itinerary_key(item, flights):
    """Identifica o mesmo itinerário repetido na resposta (ex.: em best_flights e other_flights)."""
    return tuple(
        (f.get("flight_number") or f.get("airline", ""), (f.get("departure_airport") or {}).get("time", ""))
        for f in flights
    )


def price_level(data):
    level = (data.get("price_insights") or {}).get("price_level", "")
    return level if level in ("low", "typical", "high") else ""


class SerpApiFlightProvider(HttpProvider):
    name = "serpapi_flights"
    label = "Google Flights (SerpApi)"
    quota_name = "serpapi"
    categories = (Offer.Category.TRANSPORT,)
    services = ("flight",)
    credential_settings = ("SERPAPI_API_KEY",)
    cache_ttl = 1800  # a SerpApi também guarda por 1 h consultas idênticas sem cobrar
    cache_keys = ("origin", "destination", "start_date", "end_date", "travelers")
    max_passengers = 9  # limite do Google Flights; grupos maiores são consultados para 1 adulto (total estimado)

    def ping(self, timeout):
        self.require_configured()
        self.get_json("ping", "https://serpapi.com/account.json", params={"api_key": settings.SERPAPI_API_KEY},
                      timeout=timeout, attempts=1)

    def supports(self, query):
        return query.transport_preference in ("any", "plane")

    def search(self, query, categories, timeout):
        self.require_configured()
        origin, destination = resolve_airport(query.origin), resolve_airport(query.destination)
        if origin is None or destination is None:
            raise ProviderError("Cidade de origem ou destino sem aeroporto cadastrado.")
        legs = [
            (Offer.Direction.OUTBOUND, origin, destination, query.start_date, query.origin, query.destination),
            (Offer.Direction.RETURN, destination, origin, query.end_date, query.destination, query.origin),
        ]
        passengers = query.travelers if query.travelers <= self.max_passengers else 1
        if passengers > 1:
            price_unit = Offer.PriceUnit.PER_GROUP
            price_note = f"Total do trecho para {passengers} adultos. Confirme a tarifa e as condições no vendedor."
        else:
            price_unit = Offer.PriceUnit.PER_PERSON
            price_note = "Preço por adulto e por trecho. Confirme a tarifa e as condições no vendedor."
            if query.travelers > self.max_passengers:
                price_note = f"Preço por adulto; grupo acima de {self.max_passengers} pessoas: o total é estimado."
        results = []
        for direction, src, dst, day, src_name, dst_name in legs:
            trip_params = {
                "departure_id": {"SAO": "GRU,CGH", "RIO": "GIG,SDU"}.get(src.city, src.airport),
                "arrival_id": {"SAO": "GRU,CGH", "RIO": "GIG,SDU"}.get(dst.city, dst.airport),
                "outbound_date": day.isoformat(),
                "adults": passengers,
            }
            data = self._query("flights", timeout, {
                **trip_params, "sort_by": 2, "show_hidden": "true",  # sem filtro de companhia nem de escalas
            })
            link = (data.get("search_metadata") or {}).get("google_flights_url", "")
            parsed_link = urlparse(link)
            if parsed_link.scheme != "https" or parsed_link.hostname != "www.google.com" or len(link) > 500:
                link = ""
            level = price_level(data)
            seen = set()
            for item in (data.get("best_flights") or []) + (data.get("other_flights") or []):
                flights = item.get("flights") or []
                if not flights:
                    continue
                key = itinerary_key(item, flights)
                if key in seen:
                    continue
                seen.add(key)
                airlines = list(dict.fromkeys(f.get("airline", "") for f in flights if f.get("airline")))
                stops = len(flights) - 1
                price = item.get("price")
                departure = flights[0].get("departure_airport") or {}
                arrival = flights[-1].get("arrival_airport") or {}
                logos = airline_logos(item, flights)
                results.append(OfferData(
                    category=Offer.Category.TRANSPORT, kind=Offer.Kind.FLIGHT, direction=direction,
                    title=f"{', '.join(airlines) or 'Voo'} ({f'{stops} parada(s)' if stops else 'direto'})",
                    data_kind="real", price=Decimal(str(price)) if price is not None else None,
                    currency="BRL", price_unit=price_unit, price_note=price_note,
                    origin_name=src_name, destination_name=dst_name,
                    departure_at=aware(departure.get("time"), departure.get("id")),
                    arrival_at=aware(arrival.get("time"), arrival.get("id")),
                    duration_minutes=item.get("total_duration"), booking_url=link, image_url=logos[0] if logos else "",
                    extra={"stops": stops, "passengers": passengers, "airlines": airlines, "price_level": level,
                           # Só no servidor: permite consultar depois os vendedores deste voo (booking_options).
                           "booking": {"token": item["booking_token"], "params": trip_params} if item.get("booking_token") else None,
                           "flight_numbers": [f["flight_number"] for f in flights if f.get("flight_number")],
                           "departure_local": departure.get("time", ""), "arrival_local": arrival.get("time", ""),
                           "departure_airport": departure.get("id", ""), "arrival_airport": arrival.get("id", ""),
                           "photos": [{"source": "url", "url": logo} for logo in logos]},
                ))
        return results

    def _query(self, operation, timeout, params):
        data = self.get_json(operation, "https://serpapi.com/search.json", timeout=timeout, params={
            "engine": "google_flights", "api_key": settings.SERPAPI_API_KEY,
            "type": 2, "currency": "BRL", "gl": "br", "hl": "pt-br", **params,
        })
        if not isinstance(data, dict) or data.get("error"):
            raise ProviderError("Não foi possível consultar os voos nesta fonte.")
        return data

    def booking_options(self, booking, timeout):
        """
        Vendedores de UM voo (uma consulta). Cada opção traz o pedido de compra do Google (URL + corpo de um POST).
        Bilhetes separados (sem pedido único) ficam de fora.
        https://serpapi.com/google-flights-booking-options
        """
        self.require_configured()
        data = self._query("flight_booking", timeout, {**booking["params"], "booking_token": booking["token"]})
        options = []
        for entry in data.get("booking_options") or []:
            option = entry.get("together") or {}
            request = option.get("booking_request") or {}
            url, body = request.get("url", ""), request.get("post_data", "")
            parsed = urlparse(url)
            if (parsed.scheme, parsed.hostname, parsed.path) != ("https", "www.google.com", "/travel/clk/f"):
                continue
            if not body.startswith("u=") or not option.get("book_with"):
                continue
            price = option.get("price")
            options.append({
                "seller": str(option["book_with"])[:80], "is_airline": bool(option.get("airline")),
                "total_price": str(Decimal(str(price))) if price is not None else None,
                "title": str(option.get("option_title") or "")[:80], "url": url, "body": body,
            })
        return options
