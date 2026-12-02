from django.conf import settings

from ...models import Offer
from ...services import place_photos
from ..google_places_base import GooglePlacesProvider, hours_for

# tipos do Google -> interesses do roteiro
INTERESTS = {
    "museum": "culture", "art_gallery": "culture", "performing_arts_theater": "culture", "cultural_landmark": "culture",
    "historical_landmark": "history", "historical_place": "history", "monument": "history", "church": "history",
    "park": "nature", "national_park": "nature", "zoo": "nature", "aquarium": "nature", "botanical_garden": "nature",
    "beach": "beach", "amusement_park": "adventure", "hiking_area": "adventure", "night_club": "nightlife",
    "shopping_mall": "shopping", "market": "shopping",
}


class GooglePlacesAttractionProvider(GooglePlacesProvider):
    name = "google_places_attractions"
    categories = (Offer.Category.ATTRACTION,)
    services = ("attraction",)
    query_text = "pontos turísticos e atrações"
    included_type = "tourist_attraction"

    def tier(self):
        return "pro" if settings.GOOGLE_PLACES_TIER == "pro" else settings.GOOGLE_PLACES_ATTRACTIONS_TIER

    def search(self, query, categories, timeout):
        offers = super().search(query, categories, timeout)
        place_photos.enrich([o for o in offers if not o.extra.get("photos")])  # só onde o Google não trouxe foto
        return offers

    def to_offer(self, place, query):
        offer = self.base_fields(place, Offer.Category.ATTRACTION, Offer.Kind.ATTRACTION)
        if not offer.title:
            return None
        tags = {INTERESTS[t] for t in place.get("types", []) if t in INTERESTS}
        offer.tags = sorted(tags) or ["culture"]
        offer.visit_minutes = 90
        offer.price_unit = Offer.PriceUnit.PER_PERSON
        offer.price_note = "Valor de entrada não informado pela fonte; confirme no local ou no site"
        offer.opens_at, offer.closes_at = hours_for(place.get("regularOpeningHours"), query.start_date)
        return offer
