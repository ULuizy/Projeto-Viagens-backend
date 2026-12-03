"""
Compartilhamento público de um roteiro por link secreto e revogável.

A versão pública NÃO traz usuário, origem, orçamento, observações, links de compra nem fotos (que custariam consultas).
Cada item mantém fonte, data e tipo do dado; preço desconhecido continua desconhecido.
"""

import secrets

from django.conf import settings

from ..models import Itinerary, ItineraryItem
from .costs import cost_summary


def share_url(itinerary):
    return f"{settings.FRONTEND_URL}/compartilhado/{itinerary.share_token}" if itinerary.share_token else None


def enable(itinerary):
    if not itinerary.share_token:
        itinerary.share_token = secrets.token_urlsafe(32)
        itinerary.save(update_fields=["share_token"])
    return share_url(itinerary)


def disable(itinerary):
    itinerary.share_token = None
    itinerary.save(update_fields=["share_token"])


def public_view(token):
    """Dados públicos do roteiro, ou None se o link não existe ou foi desativado."""
    itinerary = Itinerary.objects.select_related("trip").prefetch_related("days").filter(share_token=token).first()
    if itinerary is None:
        return None
    trip = itinerary.trip
    items = list(ItineraryItem.objects.filter(day__itinerary=itinerary).select_related("offer").order_by("position", "id"))
    summary = cost_summary(itinerary, items)
    return {
        "name": itinerary.name, "destination": trip.destination, "start_date": trip.start_date,
        "end_date": trip.end_date, "nights": trip.nights, "travelers": trip.travelers, "currency": trip.currency,
        "total": summary.total, "per_person": summary.per_person,
        "unknown_items": summary.unknown_items, "demo_items": summary.demo_items,
        "days": [
            {
                "number": day.number, "date": day.date,
                "items": [
                    {
                        "title": i.offer.title, "category": i.offer.category, "start_time": i.start_time,
                        "end_time": i.end_time, "address": i.offer.address, "cost": i.cost,
                        "data_kind": i.offer.data_kind, "source": i.offer.provider_label,
                        "retrieved_at": i.offer.retrieved_at,
                    }
                    for i in items if i.day_id == day.id
                ],
            }
            for day in itinerary.days.all()
        ],
    }
