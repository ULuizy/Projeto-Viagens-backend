from datetime import time

from ...models import Offer
from ..base import BaseProvider, OfferData
from ..demo_utils import DEMO, DEMO_NOTE, demo_money, demo_rating, seeded_random


class DemoRestaurantProvider(BaseProvider):
    name = "demo_restaurants"
    label = "Demonstração (restaurantes fictícios)"
    categories = (Offer.Category.RESTAURANT,)
    services = ("restaurant",)
    is_demo = True

    CUISINES = [
        "Brasileira", "Italiana", "Japonesa", "Frutos do mar", "Vegetariana",
        "Churrascaria", "Regional", "Lanchonete", "Árabe", "Contemporânea",
    ]

    def search(self, query, categories, timeout):
        rng = seeded_random(self.name, query.destination)
        results = []
        for i, cuisine in enumerate(self.CUISINES):
            lunch_only = i % 4 == 3
            results.append(
                OfferData(
                    category=Offer.Category.RESTAURANT,
                    kind=Offer.Kind.RESTAURANT,
                    title=f"Restaurante Exemplo {cuisine}",
                    data_kind=DEMO,
                    price=demo_money(rng, 30, 180),
                    price_unit=Offer.PriceUnit.PER_PERSON,
                    price_note=f"{DEMO_NOTE}; estimativa por pessoa",
                    rating=demo_rating(rng),
                    rating_count=rng.randint(10, 600),
                    address=f"Rua fictícia {i + 1}, {query.destination}",
                    cuisine=cuisine,
                    opens_at=time(11, 30),
                    closes_at=time(15, 30) if lunch_only else time(23, 0),
                    visit_minutes=90,
                    tags=["gastronomy"],
                    external_id=f"demo-rest-{i}",
                )
            )
        return results
