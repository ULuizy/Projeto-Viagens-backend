"""
ClickBus (https://www.clickbus.com.br) — oferece API e white label a parceiros comerciais; não há documentação
pública. Solicite acesso ao time comercial/de parcerias da ClickBus antes de implementar.
"""

from ...models import Offer
from ..pending import PendingProvider


class ClickBusBusProvider(PendingProvider):
    name = "clickbus_buses"
    label = "ClickBus"
    categories = (Offer.Category.TRANSPORT,)
    services = ("bus",)
    credential_settings = ("CLICKBUS_API_KEY",)
    affiliate = True

    def supports(self, query):
        return query.transport_preference in ("any", "bus")
