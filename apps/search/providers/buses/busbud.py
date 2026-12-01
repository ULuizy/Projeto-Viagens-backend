"""
Busbud (https://www.busbud.com/en/distribution) — API para parceiros de distribuição.
A documentação técnica só é liberada após o cadastro no programa de parceiros.
"""

from ...models import Offer
from ..pending import PendingProvider


class BusbudBusProvider(PendingProvider):
    name = "busbud_buses"
    label = "Busbud"
    categories = (Offer.Category.TRANSPORT,)
    services = ("bus",)
    credential_settings = ("BUSBUD_TOKEN",)
    affiliate = True

    def supports(self, query):
        return query.transport_preference in ("any", "bus")
