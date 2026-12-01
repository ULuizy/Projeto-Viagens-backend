from decimal import Decimal

from ...models import Offer
from ..osm_base import OsmProvider

# (chave OSM, valor) -> (interesses do roteiro, minutos de visita)
TYPES = {
    ("tourism", "museum"): (["culture", "history"], 120),
    ("tourism", "gallery"): (["culture"], 90),
    ("tourism", "attraction"): (["culture"], 90),
    ("tourism", "viewpoint"): (["nature"], 45),
    ("tourism", "zoo"): (["nature"], 180),
    ("tourism", "aquarium"): (["nature"], 120),
    ("tourism", "theme_park"): (["adventure"], 240),
    ("historic", "monument"): (["history", "culture"], 60),
    ("historic", "castle"): (["history"], 90),
    ("historic", "fort"): (["history"], 90),
    ("historic", "ruins"): (["history"], 60),
    ("historic", "memorial"): (["history"], 45),
    ("leisure", "park"): (["nature"], 90),
    ("leisure", "nature_reserve"): (["nature", "adventure"], 150),
    ("natural", "beach"): (["beach", "nature"], 150),
}


class OsmAttractionProvider(OsmProvider):
    name = "osm_attractions"
    categories = (Offer.Category.ATTRACTION,)
    services = ("attraction",)
    selectors = (
        '["tourism"~"^(museum|gallery|attraction|viewpoint|zoo|aquarium|theme_park)$"]["name"]',
        '["historic"~"^(monument|castle|fort|ruins|memorial)$"]["name"]',
        '["leisure"~"^(park|nature_reserve)$"]["name"]',
        '["natural"="beach"]["name"]',
    )

    def to_offer(self, element, query):
        tags = element["tags"]
        offer = self.base_fields(element, query, Offer.Category.ATTRACTION, Offer.Kind.ATTRACTION)
        interests, minutes = next(
            (value for (key, kind), value in TYPES.items() if tags.get(key) == kind), (["culture"], 90)
        )
        offer.tags = interests
        offer.visit_minutes = minutes
        offer.price_unit = Offer.PriceUnit.PER_PERSON
        if tags.get("fee") == "no":
            offer.price = Decimal("0.00")
            offer.price_note = "Gratuito, segundo o OpenStreetMap"
        else:
            offer.price_note = "Valor não informado pela fonte"
        return offer
