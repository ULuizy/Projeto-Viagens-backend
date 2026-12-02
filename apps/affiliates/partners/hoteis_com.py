"""
Hoteis.com (Hotels.com no Brasil), do Expedia Group, pelo Travel Creator Program.

Os links rastreados são gerados no Creator Toolbox (logado) e cadastrados no admin (*Links de afiliado*). Veja
`registered.py` e o README.
"""

from ...search.models import Offer
from .registered import RegisteredLinkPartner


class HoteisComPartner(RegisteredLinkPartner):
    key = "hoteis_com"
    label = "Hoteis.com"
    categories = (Offer.Category.ACCOMMODATION,)
    # A fonte (Google Hotels) escreve o nome do site em inglês ("Hotels.com") ou em português.
    deal_markers = ("hotels.com", "hoteis.com")
    disclosure = (
        "Link de afiliado: o TripRoteiro pode receber uma comissão se você reservar pela Hoteis.com, "
        "sem custo adicional para você."
    )
