"""Regras de cálculo de custo das ofertas, considerando a unidade do preço."""

from decimal import Decimal

from .models import Offer


def default_quantity(price_unit, trip):
    """Quantidade padrão a multiplicar pelo preço, conforme a unidade."""
    if price_unit == Offer.PriceUnit.PER_PERSON:
        return trip.travelers
    if price_unit == Offer.PriceUnit.PER_NIGHT:
        return max(trip.nights, 1)
    return 1


def estimate_total(offer, trip):
    """Custo estimado da oferta para a viagem inteira, ou None se o preço for desconhecido."""
    if offer.price is None:
        return None
    return (offer.price * default_quantity(offer.price_unit, trip)).quantize(Decimal("0.01"))
