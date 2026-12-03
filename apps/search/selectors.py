"""Consultas de comparação de ofertas."""

from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from .models import Offer
from .pricing import estimate_total
from .services.manual import PROVIDER as MANUAL_PROVIDER

SORT_OPTIONS = {
    "best_value": "Melhor custo-benefício",
    "price": "Menor custo estimado",
    "-rating": "Melhor avaliação",
    "duration": "Menor duração",
    "stops": "Menos escalas",
    "departure": "Horário de partida",
}

BEST_VALUE_MIN_RATING = Decimal("4.0")

# Custo-benefício de voos (não têm avaliação): preço + valor do tempo de viagem + incômodo de cada escala.
FLIGHT_COST_PER_MINUTE = Decimal("0.50")  # R$ 30 por hora de viagem
FLIGHT_COST_PER_STOP = Decimal("60")

# Critérios transparentes dos destaques, expostos na documentação da API e na interface.
HIGHLIGHT_CRITERIA = {
    "cheapest": "Menor custo estimado para a viagem entre os resultados desta pesquisa.",
    "best_value": (
        f"Menor custo estimado entre as opções com avaliação a partir de {BEST_VALUE_MIN_RATING}. Em voos, menor "
        f"valor de preço + R$ {FLIGHT_COST_PER_MINUTE} por minuto de viagem + R$ {FLIGHT_COST_PER_STOP} por escala."
    ),
    "fastest": "Menor duração entre as opções de transporte do mesmo trecho.",
}


def job_offers(job):
    """Resultados da pesquisa mais as passagens que o usuário informou na viagem (valem para qualquer pesquisa)."""
    return Offer.objects.filter(Q(search_job=job) | Q(trip_id=job.trip_id, provider=MANUAL_PROVIDER))


def compare_offers(
    job, category, sort="price", max_price=None, min_rating=None, kind=None, direction=None,
    max_stops=None, airline=None, max_duration=None,
):
    """
    Ofertas de uma pesquisa, com custo estimado para a viagem, destaques, filtros e ordenação.

    A ordenação por preço usa o custo estimado da viagem inteira (viajantes e
    diárias), para não comparar diária com total. Ofertas sem dado para o
    critério escolhido vão para o fim da lista.
    """
    trip = job.trip
    qs = job_offers(job).filter(category=category)
    if kind:
        qs = qs.filter(kind=kind)
    if direction:
        qs = qs.filter(direction=direction)
    if min_rating is not None:
        qs = qs.filter(rating__gte=min_rating)

    stale_before = timezone.now() - timedelta(hours=settings.SEARCH_STALE_AFTER_HOURS)
    airline = (airline or "").strip().lower()
    offers = []
    for offer in qs:
        stops = offer.extra.get("stops")
        if max_stops is not None and stops is not None and stops > max_stops:
            continue
        if max_duration is not None and offer.duration_minutes and offer.duration_minutes > max_duration:
            continue
        if airline and not any(airline in str(name).lower() for name in offer.extra.get("airlines", [])):
            continue
        offer.trip = trip  # evita uma consulta por oferta (os links de reserva usam as datas da viagem)
        offer.estimated_total = estimate_total(offer, trip)
        offer.travelers = trip.travelers
        offer.is_stale = offer.retrieved_at < stale_before
        offer.highlights = []
        if max_price is not None and (offer.estimated_total is None or offer.estimated_total > max_price):
            continue
        offers.append(offer)

    _mark_highlights(offers)

    keys = {
        # Destaques de custo-benefício primeiro; depois, menor custo estimado.
        "best_value": lambda o: (0 if "best_value" in o.highlights else 1, _flight_score(o) or o.estimated_total)
        if o.estimated_total is not None else None,
        "price": lambda o: o.estimated_total,
        "-rating": lambda o: -o.rating if o.rating is not None else None,
        "duration": lambda o: o.duration_minutes,
        "stops": lambda o: (o.extra["stops"], o.estimated_total or 0) if o.extra.get("stops") is not None else None,
        "departure": lambda o: o.departure_at,
    }
    key = keys.get(sort, keys["price"])
    offers.sort(key=lambda o: (key(o) is None, key(o) if key(o) is not None else 0))
    return offers


def _mark_highlights(offers):
    """Marca destaques por grupo (trecho, no caso de transporte); empates recebem o mesmo destaque."""
    groups = {}
    for offer in offers:
        groups.setdefault(offer.direction, []).append(offer)
    for group in groups.values():
        priced = [o for o in group if o.estimated_total is not None]
        _mark_min(priced, lambda o: o.estimated_total, "cheapest")
        rated = [o for o in priced if o.rating is not None and o.rating >= BEST_VALUE_MIN_RATING]
        _mark_min(rated, lambda o: o.estimated_total, "best_value")
        flights = [o for o in priced if _flight_score(o) is not None]
        _mark_min(flights, _flight_score, "best_value")
        timed = [o for o in group if o.category == Offer.Category.TRANSPORT and o.duration_minutes]
        _mark_min(timed, lambda o: o.duration_minutes, "fastest")


def _mark_min(offers, key, label):
    if not offers:
        return
    best = min(key(o) for o in offers)
    for offer in offers:
        if key(offer) == best:
            offer.highlights.append(label)


def _flight_score(offer):
    """Custo-benefício de um voo: preço total + tempo e escalas de cada viajante (menor é melhor). None se faltar dado."""
    stops = offer.extra.get("stops")
    if offer.kind != Offer.Kind.FLIGHT or offer.estimated_total is None or not offer.duration_minutes or stops is None:
        return None
    return offer.estimated_total + offer.travelers * (FLIGHT_COST_PER_MINUTE * offer.duration_minutes + FLIGHT_COST_PER_STOP * stops)
