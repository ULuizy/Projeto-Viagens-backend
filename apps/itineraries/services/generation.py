"""Geração de roteiro por regras simples (sem IA)."""

from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils.dateparse import parse_datetime

from apps.search.models import Offer
from apps.search.pricing import default_quantity, estimate_total
from apps.search.providers.registry import get_providers

from ..models import Itinerary, ItineraryDay, ItineraryItem
from .timeutils import from_minutes as _time
from .timeutils import local as _local
from .timeutils import to_minutes as _minutes
from .travel import travel_minutes

DAY_START = 9 * 60  # 09:00
DAY_END = 22 * 60  # 22:00
LUNCH = 12 * 60 + 30
DINNER = 19 * 60 + 30
ARRIVAL_BUFFER = 60  # minutos após a chegada até a primeira atividade
DEPARTURE_BUFFER = {Offer.Kind.FLIGHT: 180, Offer.Kind.BUS: 90}
MEAL_MINUTES = 90


def _priced(offers, trip):
    """Ofertas com preço conhecido, na moeda da viagem, anotadas com custo total."""
    result = []
    for offer in offers:
        if offer.price is None or offer.currency != trip.currency:
            continue
        offer.estimated_total = estimate_total(offer, trip)
        result.append(offer)
    return result


def _cheapest(offers):
    return min(offers, key=lambda o: (o.estimated_total, o.duration_minutes or 0), default=None)


def _pick_transport(trip, direction):
    job = next((j for j in trip.search_jobs.all() if Offer.Category.TRANSPORT in j.categories), None)
    if not job:
        return None
    qs = trip.offers.filter(category=Offer.Category.TRANSPORT, direction=direction, search_job=job,
                            provider__in=[provider.name for provider in get_providers()],
                            departure_at__isnull=False, arrival_at__isnull=False)
    if trip.transport_preference == "plane":
        qs = qs.filter(kind=Offer.Kind.FLIGHT)
    elif trip.transport_preference == "bus":
        qs = qs.filter(kind=Offer.Kind.BUS)
    return _cheapest(_priced(qs, trip))


def _transport_times(offer):
    departure = parse_datetime(offer.extra.get("departure_local", ""))
    arrival = parse_datetime(offer.extra.get("arrival_local", ""))
    return departure or _local(offer.departure_at), arrival or _local(offer.arrival_at)


def _pick_accommodation(trip, available_budget):
    qs = trip.offers.filter(category=Offer.Category.ACCOMMODATION)
    if trip.accommodation_type != "any":
        qs = qs.filter(kind=trip.accommodation_type)
    offers = _priced(qs, trip)
    # Até metade do orçamento restante: melhor avaliação; senão, a mais barata.
    affordable = [o for o in offers if o.estimated_total <= available_budget / 2]
    if affordable:
        return max(affordable, key=lambda o: (o.rating or 0, -o.estimated_total))
    return _cheapest(offers)


def _fits_hours(offer, start, duration):
    if offer.opens_at and start < _minutes(offer.opens_at):
        return False
    if offer.closes_at and start + duration > _minutes(offer.closes_at):
        return False
    return True


def _add(day, offer, trip, start=None, end=None, position=0):
    return ItineraryItem.objects.create(
        day=day,
        offer=offer,
        start_time=_time(start) if start is not None else None,
        end_time=_time(end) if end is not None else None,
        quantity=default_quantity(offer.price_unit, trip),
        position=position,
    )


@transaction.atomic
def create_itinerary(trip, name=""):
    """Cria um roteiro vazio com um dia para cada data da viagem."""
    itinerary = Itinerary.objects.create(trip=trip, name=name or f"Roteiro {trip.destination}")
    ItineraryDay.objects.bulk_create(
        ItineraryDay(itinerary=itinerary, date=trip.start_date + timedelta(days=i), number=i + 1)
        for i in range(trip.days)
    )
    return itinerary


@transaction.atomic
def generate_itinerary(trip, name=""):
    """Cria um roteiro dia a dia a partir das ofertas já pesquisadas para a viagem."""
    itinerary = create_itinerary(trip, name)
    days = list(itinerary.days.all())
    remaining = trip.total_budget
    positions = {day.pk: 0 for day in days}

    def add(day, offer, start=None, end=None):
        nonlocal remaining
        positions[day.pk] += 1
        item = _add(day, offer, trip, start, end, positions[day.pk])
        remaining -= item.cost or 0
        return item

    # Janela disponível de cada dia: começa às 09h e termina às 22h por padrão.
    windows = {day.pk: [DAY_START, DAY_END] for day in days}

    outbound = _pick_transport(trip, Offer.Direction.OUTBOUND)
    if outbound:
        dep, arr = _transport_times(outbound)
        same_day = arr.date() == days[0].date
        add(days[0], outbound, _minutes(dep.time()), _minutes(arr.time()) if same_day else None)
        windows[days[0].pk][0] = _minutes(arr.time()) + ARRIVAL_BUFFER if same_day else DAY_END

    return_trip = _pick_transport(trip, Offer.Direction.RETURN)
    if return_trip:
        dep, arr = _transport_times(return_trip)
        last_day = days[-1]
        windows[last_day.pk][1] = min(
            windows[last_day.pk][1], _minutes(dep.time()) - DEPARTURE_BUFFER.get(return_trip.kind, 120)
        )
        return_item_day = last_day
    else:
        return_item_day = None

    if trip.nights > 0:
        accommodation = _pick_accommodation(trip, remaining - (return_trip.estimated_total if return_trip else 0))
        if accommodation:
            add(days[0], accommodation)

    if return_trip:
        # Reserva o valor da volta antes de distribuir o restante entre os dias.
        remaining -= return_trip.estimated_total

    _plan_activities(trip, days, windows, remaining, add)

    if return_item_day:
        dep, arr = _transport_times(return_trip)
        positions[return_item_day.pk] += 1
        _add(
            return_item_day,
            return_trip,
            trip,
            _minutes(dep.time()),
            _minutes(arr.time()) if arr.date() == return_item_day.date else None,
            positions[return_item_day.pk],
        )
    return itinerary


def _plan_activities(trip, days, windows, budget, add):
    """Distribui atrações e refeições pelos dias, respeitando horários e orçamento diário."""
    interests = set(trip.interests)
    attractions = _priced(trip.offers.filter(category=Offer.Category.ATTRACTION), trip)
    attractions.sort(key=lambda o: (-len(interests.intersection(o.tags)), o.estimated_total, -(o.rating or 0)))
    restaurants = _priced(trip.offers.filter(category=Offer.Category.RESTAURANT), trip)
    restaurants.sort(key=lambda o: (o.estimated_total, -(o.rating or 0)))
    used_attractions, used_restaurants = set(), set()
    budget = max(budget, Decimal("0"))

    for index, day in enumerate(days):
        start, end = windows[day.pk]
        days_left = len(days) - index
        allowance = budget / days_left
        spent = Decimal("0")
        cursor = start
        previous = None  # último local visitado, para estimar o deslocamento
        plan = [("attraction", None), ("restaurant", LUNCH), ("attraction", None), ("restaurant", DINNER)]
        for slot, fixed in plan:
            if slot == "restaurant" and fixed and cursor > fixed + 60:
                continue  # refeição já passou
            if slot == "attraction":
                used = used_attractions
                candidates = [o for o in attractions if o.pk not in used]  # não repete atrações
            else:
                used = used_restaurants
                candidates = sorted(restaurants, key=lambda o: o.pk in used)  # prefere variar
            choice = None
            for offer in candidates:
                arrival = cursor + (travel_minutes(previous, offer) if previous else 0)
                slot_start = max(arrival, fixed) if fixed else arrival
                duration = offer.visit_minutes or (MEAL_MINUTES if slot == "restaurant" else 120)
                if slot_start + duration > end or not _fits_hours(offer, slot_start, duration):
                    continue
                if spent + offer.estimated_total > allowance:
                    continue
                choice = (offer, slot_start, duration)
                break
            if not choice:
                continue
            offer, slot_start, duration = choice
            add(day, offer, slot_start, slot_start + duration)
            used.add(offer.pk)
            spent += offer.estimated_total
            cursor = slot_start + duration
            previous = offer
        budget -= spent
