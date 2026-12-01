from datetime import time
from decimal import Decimal

from ...models import Offer
from ..base import BaseProvider, OfferData
from ..demo_utils import DEMO, DEMO_NOTE, demo_money, demo_rating, seeded_random


class DemoAttractionProvider(BaseProvider):
    name = "demo_attractions"
    label = "Demonstração (atrações fictícias)"
    categories = (Offer.Category.ATTRACTION,)
    services = ("attraction",)
    is_demo = True

    # (nome, interesses, faixa de preço ou None = gratuito, abre, fecha, minutos)
    OPTIONS = [
        ("Museu Exemplo de Arte", ["culture"], (20, 60), time(10, 0), time(17, 0), 120),
        ("Museu Exemplo de História", ["history", "culture"], None, time(9, 0), time(17, 0), 120),
        ("Parque Exemplo Central", ["nature"], None, time(6, 0), time(18, 0), 120),
        ("Trilha Exemplo do Mirante", ["nature", "adventure"], None, time(7, 0), time(16, 0), 180),
        ("Praia Exemplo", ["beach", "nature"], None, None, None, 180),
        ("Passeio de Barco Exemplo", ["beach", "adventure"], (80, 200), time(9, 0), time(16, 0), 180),
        ("Centro Histórico Exemplo", ["history", "culture"], None, None, None, 150),
        ("Mercado Exemplo", ["gastronomy", "shopping"], None, time(8, 0), time(18, 0), 90),
        ("Feira de Artesanato Exemplo", ["shopping", "culture"], None, time(9, 0), time(20, 0), 90),
        ("Tirolesa Exemplo", ["adventure"], (90, 180), time(9, 0), time(17, 0), 90),
        ("Teatro Exemplo", ["culture", "nightlife"], (40, 150), time(19, 0), time(23, 0), 150),
        ("Bairro Boêmio Exemplo", ["nightlife", "gastronomy"], None, time(18, 0), time(23, 59), 180),
        ("Aquário Exemplo", ["nature"], (50, 120), time(9, 0), time(18, 0), 120),
        ("Mirante Exemplo", ["nature"], (15, 40), time(8, 0), time(19, 0), 60),
    ]

    def search(self, query, categories, timeout):
        rng = seeded_random(self.name, query.destination)
        results = []
        for i, (title, tags, price_range, opens, closes, minutes) in enumerate(self.OPTIONS):
            price = demo_money(rng, *price_range) if price_range else Decimal("0.00")
            results.append(
                OfferData(
                    category=Offer.Category.ATTRACTION,
                    kind=Offer.Kind.ATTRACTION,
                    title=title,
                    data_kind=DEMO,
                    price=price,
                    price_unit=Offer.PriceUnit.PER_PERSON,
                    price_note=DEMO_NOTE,
                    rating=demo_rating(rng),
                    rating_count=rng.randint(10, 2000),
                    address=f"Local fictício {i + 1}, {query.destination}",
                    opens_at=opens,
                    closes_at=closes,
                    visit_minutes=minutes,
                    tags=tags,
                    external_id=f"demo-attr-{i}",
                )
            )
        return results
