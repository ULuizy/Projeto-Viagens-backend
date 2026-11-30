"""Cálculo de custos do roteiro. Valores desconhecidos nunca são tratados como zero."""

from dataclasses import dataclass
from decimal import Decimal

from apps.search.models import Offer


@dataclass
class CostSummary:
    by_category: dict  # chave = Offer.Category (transporte, hospedagem, alimentação, passeios)
    total: Decimal
    per_person: Decimal
    budget: Decimal
    balance: Decimal
    unknown_items: int  # sem preço conhecido: fora do total
    foreign_currency_items: int  # em outra moeda: fora do total
    estimate_items: int  # preços estimados (não consultados no fornecedor)
    demo_items: int  # dados fictícios de demonstração

    @property
    def over_budget(self):
        return self.balance < 0

    @property
    def is_complete(self):
        """Se o total inclui todos os itens (sem valores desconhecidos ou em outra moeda)."""
        return not (self.unknown_items or self.foreign_currency_items)


def itinerary_items(itinerary):
    """Todos os itens do roteiro, na ordem dos dias e posições."""
    return [
        item
        for day in itinerary.days.prefetch_related("items__offer")
        for item in day.items.all()
    ]


def cost_summary(itinerary, items=None):
    trip = itinerary.trip
    items = itinerary_items(itinerary) if items is None else items
    by_category = {category: Decimal("0.00") for category in Offer.Category.values}
    total = Decimal("0.00")
    unknown = foreign = estimates = demo = 0
    for item in items:
        offer = item.offer
        estimates += offer.data_kind == Offer.DataKind.ESTIMATE
        demo += offer.data_kind == Offer.DataKind.DEMO
        if item.cost is None:
            unknown += 1
            continue
        if offer.currency != trip.currency:
            foreign += 1
            continue
        by_category[offer.category] += item.cost
        total += item.cost
    budget = trip.total_budget
    return CostSummary(
        by_category=by_category,
        total=total,
        per_person=(total / trip.travelers).quantize(Decimal("0.01")),
        budget=budget,
        balance=budget - total,
        unknown_items=unknown,
        foreign_currency_items=foreign,
        estimate_items=estimates,
        demo_items=demo,
    )
