from ...models import Offer
from ..base import BaseProvider, OfferData
from ..demo_utils import DEMO, DEMO_NOTE, demo_money, demo_rating, seeded_random


class DemoAccommodationProvider(BaseProvider):
    name = "demo_accommodations"
    label = "Demonstração (hospedagem fictícia)"
    categories = (Offer.Category.ACCOMMODATION,)
    services = ("accommodation",)
    is_demo = True

    OPTIONS = [
        (Offer.Kind.HOTEL, "Hotel Exemplo Centro", (250, 650)),
        (Offer.Kind.HOTEL, "Hotel Exemplo Executivo", (200, 450)),
        (Offer.Kind.HOTEL, "Hotel Exemplo Vista", (400, 900)),
        (Offer.Kind.POUSADA, "Pousada Exemplo Jardim", (150, 380)),
        (Offer.Kind.POUSADA, "Pousada Exemplo Recanto", (180, 420)),
        (Offer.Kind.HOSTEL, "Hostel Exemplo", (60, 160)),
        (Offer.Kind.APARTMENT, "Apartamento Exemplo", (180, 500)),
        (Offer.Kind.APARTMENT, "Casa Exemplo", (300, 750)),
    ]

    def search(self, query, categories, timeout):
        rng = seeded_random(self.name, query.destination, query.start_date, query.travelers)
        results = []
        for i, (kind, title, price_range) in enumerate(self.OPTIONS):
            if query.accommodation_type not in ("any", kind):
                continue
            results.append(
                OfferData(
                    category=Offer.Category.ACCOMMODATION,
                    kind=kind,
                    title=title,
                    data_kind=DEMO,
                    price=demo_money(rng, *price_range),
                    price_unit=Offer.PriceUnit.PER_NIGHT,
                    price_note=f"{DEMO_NOTE}; diária para {query.travelers} hóspede(s)",
                    rating=demo_rating(rng),
                    rating_count=rng.randint(20, 900),
                    address=f"Bairro fictício {i + 1}, {query.destination}",
                    external_id=f"demo-acc-{i}",
                )
            )
        return results
