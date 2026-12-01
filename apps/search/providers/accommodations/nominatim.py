from ..nominatim_base import NominatimSource
from .osm import OsmAccommodationProvider

PHRASES = {"hotel": ("hotel",), "pousada": ("guest house",), "hostel": ("hostel",), "apartment": ("apartment",)}


class NominatimAccommodationProvider(NominatimSource, OsmAccommodationProvider):
    name = "nominatim_accommodations"
    phrases = ("hotel", "guest house", "hostel")
    allowed = {"tourism": {"hotel", "motel", "hostel", "guest_house", "apartment", "chalet"}}

    def phrases_for(self, query):
        return PHRASES.get(query.accommodation_type, self.phrases)
