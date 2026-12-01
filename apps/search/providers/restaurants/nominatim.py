from ..nominatim_base import NominatimSource
from .osm import OsmRestaurantProvider


class NominatimRestaurantProvider(NominatimSource, OsmRestaurantProvider):
    name = "nominatim_restaurants"
    phrases = ("restaurant", "cafe")
    allowed = {"amenity": {"restaurant", "fast_food", "cafe", "bar", "pub", "food_court"}}
