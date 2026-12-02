from ...models import Offer
from ..google_places_base import GooglePlacesProvider

KINDS = {
    "hostel": Offer.Kind.HOSTEL,
    "bed_and_breakfast": Offer.Kind.POUSADA,
    "guest_house": Offer.Kind.POUSADA,
    "inn": Offer.Kind.POUSADA,
    "apartment_building": Offer.Kind.APARTMENT,
    "cottage": Offer.Kind.APARTMENT,
}
QUERIES = {Offer.Kind.HOSTEL: "hostels", Offer.Kind.POUSADA: "pousadas", Offer.Kind.APARTMENT: "apartamentos para temporada"}


class GooglePlacesAccommodationProvider(GooglePlacesProvider):
    """Localização, avaliação e site das hospedagens. O Google não informa diárias: o preço fica desconhecido."""

    name = "google_places_accommodations"
    categories = (Offer.Category.ACCOMMODATION,)
    services = ("accommodation",)
    query_text = "hotéis e pousadas"
    included_type = "lodging"
    replaced_by = ("serpapi_hotels",)  # o Google Hotels traz as mesmas hospedagens, já com diárias

    def search(self, query, categories, timeout):
        self.query_text = QUERIES.get(query.accommodation_type, "hotéis e pousadas")
        return super().search(query, categories, timeout)

    def to_offer(self, place, query):
        kind = next((KINDS[t] for t in place.get("types", []) if t in KINDS), Offer.Kind.HOTEL)
        if query.accommodation_type not in ("any", kind):
            return None
        offer = self.base_fields(place, Offer.Category.ACCOMMODATION, kind)
        if not offer.title:
            return None
        offer.price_unit = Offer.PriceUnit.PER_NIGHT
        offer.price_note = "Diária não informada pela fonte; consulte o site do estabelecimento"
        return offer
