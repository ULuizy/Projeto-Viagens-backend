"""Conversão dos resultados dos provedores em ofertas persistidas."""

from dataclasses import asdict
from decimal import Decimal
from urllib.parse import urlparse

from django.db import transaction

from ..models import Offer


def safe_booking_url(url):
    """
    Aceita apenas links http(s) (evita esquemas como javascript:).

    Ponto único de tratamento dos links de reserva: parâmetros de afiliado e a
    identificação comercial serão aplicados aqui quando houver acordos.
    """
    if not url:
        return ""
    return url if urlparse(url).scheme in ("http", "https") else ""


def build_offer(trip, job, provider, data, retrieved_at):
    if data.category not in Offer.Category.values or data.data_kind not in Offer.DataKind.values:
        raise ValueError(f"categoria ou tipo de dado inválido: {data.category}/{data.data_kind}")
    if data.price is not None and Decimal(data.price) < 0:
        raise ValueError("preço negativo")
    values = asdict(data)
    values["booking_url"] = safe_booking_url(provider.affiliate_url(values["booking_url"]) if values["booking_url"] else "")
    if provider.affiliate and values["booking_url"]:
        values["extra"] = {**values["extra"], "affiliate": True}
    values["image_url"] = values["image_url"] if urlparse(values["image_url"]).scheme == "https" else ""
    values["title"] = values["title"][:200]
    return Offer(
        trip=trip,
        search_job=job,
        provider=provider.name,
        provider_label=provider.label,
        retrieved_at=retrieved_at,
        **values,
    )


@transaction.atomic
def replace_provider_offers(trip, job, provider, categories, offers):
    """
    Substitui os resultados anteriores do provedor pelos novos.

    Ofertas usadas em roteiros ou favoritadas são preservadas (histórico do preço consultado).
    Idempotente: reexecutar a mesma pesquisa não duplica ofertas.
    """
    trip.offers.filter(provider=provider.name, category__in=categories).exclude(
        itinerary_items__isnull=False
    ).exclude(favorites__isnull=False).delete()
    Offer.objects.bulk_create(offers)
