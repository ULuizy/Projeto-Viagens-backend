"""Edição de roteiros: adicionar, mover, atualizar e remover itens."""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max

from apps.search.pricing import default_quantity

from ..models import ItineraryItem


def _next_position(day):
    return (day.items.aggregate(m=Max("position"))["m"] or 0) + 1


def add_offer(day, offer, start_time=None, end_time=None, quantity=None, notes=""):
    trip = day.itinerary.trip
    if offer.trip_id != trip.pk:
        raise ValidationError("A oferta não pertence a esta viagem.")
    item = ItineraryItem.objects.create(
        day=day,
        offer=offer,
        start_time=start_time,
        end_time=end_time,
        quantity=quantity or default_quantity(offer.price_unit, trip),
        notes=notes,
        position=_next_position(day),
    )
    _touch(day.itinerary)
    return item


def update_item(item, **changes):
    new_day = changes.pop("day", None)
    # Compara com o valor salvo: formulários podem já ter alterado item.day em memória.
    saved_day_id = ItineraryItem.objects.filter(pk=item.pk).values_list("day_id", flat=True).first()
    if new_day and new_day.pk != saved_day_id:
        if new_day.itinerary_id != item.day.itinerary_id:
            raise ValidationError("O dia não pertence a este roteiro.")
        item.day = new_day
        item.position = _next_position(new_day)
    for field, value in changes.items():
        setattr(item, field, value)
    item.full_clean()
    item.save()
    _touch(item.day.itinerary)
    return item


@transaction.atomic
def move_item(item, direction):
    """Troca o item de posição com o vizinho anterior ('up') ou seguinte ('down') no mesmo dia."""
    items = list(item.day.items.order_by("position", "id"))
    for pos, it in enumerate(items, start=1):
        it.position = pos
    index = next(i for i, it in enumerate(items) if it.pk == item.pk)
    target = index - 1 if direction == "up" else index + 1
    if 0 <= target < len(items):
        items[index].position, items[target].position = items[target].position, items[index].position
    ItineraryItem.objects.bulk_update(items, ["position"])
    _touch(item.day.itinerary)


def remove_item(item):
    itinerary = item.day.itinerary
    item.delete()
    _touch(itinerary)


def _touch(itinerary):
    itinerary.save(update_fields=["updated_at"])
