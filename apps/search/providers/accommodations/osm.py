from ...models import Offer
from ..osm_base import OsmProvider

KINDS = {
    "hotel": Offer.Kind.HOTEL,
    "motel": Offer.Kind.HOTEL,
    "hostel": Offer.Kind.HOSTEL,
    "guest_house": Offer.Kind.POUSADA,
    "apartment": Offer.Kind.APARTMENT,
    "chalet": Offer.Kind.APARTMENT,
}


class OsmAccommodationProvider(OsmProvider):
    """Localização e tipo de hospedagem. O OSM não informa diárias: o preço fica desconhecido."""

    name = "osm_accommodations"
    categories = (Offer.Category.ACCOMMODATION,)
    services = ("accommodation",)
    selectors = ('["tourism"~"^(hotel|motel|hostel|guest_house|apartment|chalet)$"]["name"]',)

    def to_offer(self, element, query):
        kind = KINDS.get(element["tags"].get("tourism"), Offer.Kind.HOTEL)
        if query.accommodation_type not in ("any", kind):
            return None
        offer = self.base_fields(element, query, Offer.Category.ACCOMMODATION, kind)
        offer.price_unit = Offer.PriceUnit.PER_NIGHT
        offer.price_note = "Diária não informada pela fonte; consulte o site do estabelecimento"
        return offer
