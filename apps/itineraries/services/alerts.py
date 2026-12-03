"""Alertas do roteiro: informações ausentes, conflitos de horário e orçamento."""

from datetime import datetime, timedelta

from django.conf import settings
from django.utils import timezone

from apps.search.models import Offer

from .costs import cost_summary, itinerary_items
from .travel import distance_km, travel_minutes


def build_alerts(itinerary, items=None, summary=None):
    """Lista de {"level": info|warning|danger, "message": str}."""
    trip = itinerary.trip
    items = itinerary_items(itinerary) if items is None else items
    summary = summary or cost_summary(itinerary, items)
    alerts = []

    def alert(level, message):
        alerts.append({"level": level, "message": message})

    directions = {i.offer.direction for i in items if i.offer.category == Offer.Category.TRANSPORT}
    if Offer.Direction.OUTBOUND not in directions:
        alert("warning", "Transporte de ida não selecionado.")
    if Offer.Direction.RETURN not in directions:
        alert("warning", "Transporte de volta não selecionado.")
    if trip.nights > 0 and not any(i.offer.category == Offer.Category.ACCOMMODATION for i in items):
        alert("warning", "Hospedagem não selecionada.")
    if summary.over_budget:
        alert("danger", f"O roteiro ultrapassa o orçamento em R$ {-summary.balance:.2f}.")
    if summary.unknown_items:
        alert("warning", f"{summary.unknown_items} item(ns) sem preço conhecido não entram no total.")
    if summary.foreign_currency_items:
        alert("warning", f"{summary.foreign_currency_items} item(ns) em outra moeda não entram no total.")
    if summary.estimate_items:
        alert("info", f"{summary.estimate_items} item(ns) com valor estimado, não consultado no fornecedor.")
    if summary.demo_items:
        alert("info", "Este roteiro contém dados de DEMONSTRAÇÃO (fictícios), não preços reais.")

    other_group = {i.offer.extra.get("passengers") for i in items if i.offer.kind == Offer.Kind.FLIGHT} - {None, 1, trip.travelers}
    if other_group:
        alert("warning", "Há voo consultado para outra quantidade de passageiros. Pesquise novamente e troque o item.")

    stale_before = timezone.now() - timedelta(hours=settings.SEARCH_STALE_AFTER_HOURS)
    if any(not i.offer.is_demo and i.offer.retrieved_at < stale_before for i in items):
        alert(
            "info",
            f"Alguns preços foram consultados há mais de {settings.SEARCH_STALE_AFTER_HOURS} horas e podem ter mudado.",
        )

    by_day = {}
    for item in items:
        by_day.setdefault(item.day, []).append(item)
    for day, day_items in by_day.items():
        _time_alerts(day, day_items, alert)
    return alerts


def _time_alerts(day, day_items, alert):
    timed = sorted((i for i in day_items if i.start_time and i.effective_end_time), key=lambda i: i.start_time)
    for previous, current in zip(timed, timed[1:]):
        if current.start_time < previous.effective_end_time:
            alert("danger", f"{day}: conflito de horário entre “{previous}” e “{current}”.")
            continue
        if distance_km(previous.offer, current.offer) is not None:
            gap = _minutes_between(day.date, previous.effective_end_time, current.start_time)
            needed = travel_minutes(previous.offer, current.offer)
            if gap < needed:
                alert(
                    "warning",
                    f"{day}: deslocamento estimado de {needed} min entre “{previous}” e “{current}”, "
                    f"mas há só {gap} min.",
                )
    for item in day_items:
        offer = item.offer
        if item.start_time and offer.opens_at and item.start_time < offer.opens_at:
            alert("warning", f"{day}: “{item}” abre às {offer.opens_at:%H:%M}.")
        end = item.effective_end_time
        if end and offer.closes_at and end > offer.closes_at:
            alert("warning", f"{day}: “{item}” fecha às {offer.closes_at:%H:%M}.")
        if item.start_time is None and offer.category in (Offer.Category.ATTRACTION, Offer.Category.RESTAURANT):
            alert("info", f"{day}: “{item}” está sem horário definido.")


def _minutes_between(date, start, end):
    return int((datetime.combine(date, end) - datetime.combine(date, start)).total_seconds() // 60)
