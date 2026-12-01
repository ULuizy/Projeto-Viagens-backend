from decimal import Decimal

from ...models import Offer
from ..google_places_base import GooglePlacesProvider, hours_for, money


class GooglePlacesRestaurantProvider(GooglePlacesProvider):
    name = "google_places_restaurants"
    categories = (Offer.Category.RESTAURANT,)
    services = ("restaurant",)
    query_text = "restaurantes"
    included_type = "restaurant"

    def to_offer(self, place, query):
        offer = self.base_fields(place, Offer.Category.RESTAURANT, Offer.Kind.RESTAURANT)
        if not offer.title:
            return None
        offer.cuisine = ((place.get("primaryTypeDisplayName") or {}).get("text", ""))[:80]
        offer.visit_minutes = 90
        offer.tags = ["gastronomy"]
        offer.price_unit = Offer.PriceUnit.PER_PERSON
        low, currency = money((place.get("priceRange") or {}).get("startPrice"))
        high, _ = money((place.get("priceRange") or {}).get("endPrice"))
        if low is not None:
            # A faixa é do Google (por pessoa); usamos o ponto médio e sinalizamos como estimativa.
            offer.price = ((low + (high if high is not None else low)) / Decimal(2)).quantize(Decimal("0.01"))
            offer.currency = currency
            offer.data_kind = "estimate"
            offer.price_note = f"Faixa informada pelo Google: {low:.0f} a {(high if high is not None else low):.0f} {currency} por pessoa"
        else:
            offer.price_note = "Faixa de preço não informada pela fonte"
        offer.opens_at, offer.closes_at = hours_for(place.get("regularOpeningHours"), query.start_date)
        return offer
