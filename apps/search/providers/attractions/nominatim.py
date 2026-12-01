from ..nominatim_base import NominatimSource
from .osm import OsmAttractionProvider


class NominatimAttractionProvider(NominatimSource, OsmAttractionProvider):
    name = "nominatim_attractions"
    phrases = ("attraction", "museum", "park", "beach")
    allowed = {
        "tourism": {"attraction", "museum", "gallery", "viewpoint", "zoo", "aquarium", "theme_park"},
        "historic": "*",
        "leisure": {"park", "nature_reserve"},
        "natural": {"beach"},
    }
