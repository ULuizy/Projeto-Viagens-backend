from ...models import Offer
from ..demo_transport import DemoTransportProvider


class DemoFlightProvider(DemoTransportProvider):
    name = "demo_flights"
    label = "Demonstração (voos fictícios)"
    kind = Offer.Kind.FLIGHT
    services = ("flight",)
    preference = "plane"
    company = "Companhia Aérea Demo"
    options = 4
    duration_range = (60, 200)
    price_range = (350, 1500)
