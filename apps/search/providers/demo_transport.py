from datetime import timedelta

from ..models import Offer
from .base import BaseProvider, OfferData
from .demo_utils import DEMO, DEMO_NOTE, aware, demo_money, seeded_random


class DemoTransportProvider(BaseProvider):
    """Base dos provedores de transporte de demonstração (ida e volta)."""

    categories = (Offer.Category.TRANSPORT,)
    is_demo = True
    kind = ""
    preference = ""  # valor de Trip.transport_preference atendido
    company = ""
    options = 3
    duration_range = (60, 120)
    price_range = (100, 200)

    def supports(self, query):
        return query.transport_preference in ("any", self.preference)

    def search(self, query, categories, timeout):
        legs = [
            (Offer.Direction.OUTBOUND, query.origin, query.destination, query.start_date),
            (Offer.Direction.RETURN, query.destination, query.origin, query.end_date),
        ]
        results = []
        for direction, origin, destination, day in legs:
            rng = seeded_random(self.name, direction, origin, destination, day)
            for i in range(self.options):
                departure = aware(day, rng.randint(6, 21), rng.choice([0, 15, 30, 45]))
                duration = rng.randint(*self.duration_range)
                results.append(
                    OfferData(
                        category=Offer.Category.TRANSPORT,
                        kind=self.kind,
                        direction=direction,
                        title=f"{self.company} {chr(65 + i)}",
                        data_kind=DEMO,
                        price=demo_money(rng, *self.price_range),
                        price_unit=Offer.PriceUnit.PER_PERSON,
                        price_note=DEMO_NOTE,
                        origin_name=origin,
                        destination_name=destination,
                        departure_at=departure,
                        arrival_at=departure + timedelta(minutes=duration),
                        duration_minutes=duration,
                        external_id=f"{self.name}-{direction}-{i}",
                    )
                )
        return results
