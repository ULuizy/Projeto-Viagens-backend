"""
Buson (https://www.buson.com.br/seja-um-parceiro) — portal e tecnologia para o setor rodoviário (Buson Suíte).
Não há API pública documentada: solicite o manual técnico e o acesso como parceiro antes de implementar.
"""

from ...models import Offer
from ..pending import PendingProvider


class BusonBusProvider(PendingProvider):
    name = "buson_buses"
    label = "Buson"
    categories = (Offer.Category.TRANSPORT,)
    services = ("bus",)
    credential_settings = ("BUSON_API_KEY",)
    affiliate = True

    def supports(self, query):
        return query.transport_preference in ("any", "bus")
