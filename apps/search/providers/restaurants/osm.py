from ...models import Offer
from ..osm_base import OsmProvider


class OsmRestaurantProvider(OsmProvider):
    name = "osm_restaurants"
    categories = (Offer.Category.RESTAURANT,)
    services = ("restaurant",)
    selectors = ('["amenity"~"^(restaurant|fast_food|cafe|bar|pub|food_court)$"]["name"]',)

    def to_offer(self, element, query):
        tags = element["tags"]
        offer = self.base_fields(element, query, Offer.Category.RESTAURANT, Offer.Kind.RESTAURANT)
        offer.price_unit = Offer.PriceUnit.PER_PERSON
        offer.price_note = "Preço não informado pela fonte"
        offer.cuisine = tags.get("cuisine", "").split(";")[0].replace("_", " ").capitalize()[:80]
        offer.visit_minutes = 90
        offer.tags = ["gastronomy"]
        return offer
