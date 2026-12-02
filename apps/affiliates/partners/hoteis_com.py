"""
Hoteis.com (Hotels.com no Brasil), do Expedia Group, pelo Travel Creator Program.

Os links rastreados são gerados no Creator Toolbox (logado). Veja `template.py` e o README: o modelo de link vem do seu
painel (`HOTEIS_COM_LINK_TEMPLATE`) ou os links ficam cadastrados no admin. Nada de parâmetros inventados.
"""

from ...search.models import Offer
from .template import TemplateLinkPartner


class HoteisComPartner(TemplateLinkPartner):
    key = "hoteis_com"
    label = "Hoteis.com"
    categories = (Offer.Category.ACCOMMODATION,)
    template_setting = "HOTEIS_COM_LINK_TEMPLATE"
    landing_setting = "HOTEIS_COM_LANDING_TEMPLATE"
    # A fonte (Google Hotels) escreve o nome do site em inglês ("Hotels.com") ou em português.
    deal_markers = ("hotels.com", "hoteis.com")
    disclosure = (
        "O TripRoteiro pode receber uma comissão se você reservar pela Hoteis.com, sem custo adicional para você."
    )
