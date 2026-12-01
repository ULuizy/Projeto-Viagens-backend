from ...models import Offer
from ..demo_transport import DemoTransportProvider


class DemoBusProvider(DemoTransportProvider):
    name = "demo_buses"
    label = "Demonstração (ônibus fictícios)"
    kind = Offer.Kind.BUS
    services = ("bus",)
    preference = "bus"
    company = "Viação Demo"
    options = 3
    duration_range = (300, 900)
    price_range = (90, 380)
