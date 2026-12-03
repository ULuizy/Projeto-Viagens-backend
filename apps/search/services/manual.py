"""
Passagem de ônibus informada pelo usuário.

Não há fonte real de ônibus sem contrato comercial. Em vez de inventar preços, o viajante registra a passagem que
encontrou; ela entra na comparação, no roteiro e no orçamento marcada como informada por ele.
"""

from django.db.models import RestrictedError
from django.utils import timezone

from ..models import Offer

PROVIDER = "manual"
LABEL = "Informado por você"


class InUse(Exception):
    """A passagem está em um roteiro."""


def create_bus_offer(trip, data):
    outbound = data["direction"] == Offer.Direction.OUTBOUND
    departure, arrival = data.get("departure_at"), data.get("arrival_at")
    return Offer.objects.create(
        trip=trip, category=Offer.Category.TRANSPORT, kind=Offer.Kind.BUS, direction=data["direction"],
        data_kind=Offer.DataKind.ESTIMATE, provider=PROVIDER, provider_label=LABEL,
        title=data["company"], price=data["price"], price_unit=Offer.PriceUnit.PER_PERSON,
        price_note="Valor informado por você; o TripRoteiro não consultou este preço.",
        origin_name=trip.origin if outbound else trip.destination,
        destination_name=trip.destination if outbound else trip.origin,
        departure_at=departure, arrival_at=arrival,
        duration_minutes=int((arrival - departure).total_seconds() // 60) if departure and arrival else None,
        booking_url=data.get("booking_url", ""), retrieved_at=timezone.now(),
    )


def delete_offer(offer):
    try:
        offer.delete()
    except RestrictedError:
        raise InUse from None
