"""
Booking.com Demand API (https://developers.booking.com/demand/docs/getting-started/prerequisites).

Acesso restrito a Managed Affiliate Partners: exige contrato assinado, Partner Centre liberado pelo gerente de
conta, API key (Bearer) e ID de afiliado (cabeçalho X-Affiliate-Id). A busca de hospedagens é POST
/accommodations/search. Implementar somente após o acesso, seguindo o contrato OpenAPI do parceiro.
"""

from ...models import Offer
from ..pending import PendingProvider


class BookingAccommodationProvider(PendingProvider):
    name = "booking_accommodations"
    label = "Booking.com"
    categories = (Offer.Category.ACCOMMODATION,)
    services = ("accommodation",)
    credential_settings = ("BOOKING_API_KEY", "BOOKING_AFFILIATE_ID")
    affiliate = True
