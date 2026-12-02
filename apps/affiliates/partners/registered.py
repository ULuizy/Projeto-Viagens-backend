"""
Parceiro cujos links rastreados são gerados nas ferramentas oficiais do programa e cadastrados no admin.

É o caso do Expedia Group Travel Creator Program: o suporte confirmou que o programa não oferece API, SDK nem
geração automática de links e que não autoriza modificar parâmetros de rastreamento. Por isso o link cadastrado
(`AffiliateLink`) é devolvido exatamente como foi gerado: o do destino da viagem ou, na falta dele, o geral
(destino em branco). O sistema não acrescenta datas, hóspedes nem a hospedagem ("Consultar").
Sem link cadastrado, ou com URL que não seja https, não há botão.
"""

import re
import unicodedata

from django.core.cache import cache

from ..models import AffiliateLink
from .base import AffiliatePartner, BuiltLink, money


def normalize(text):
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    plain = re.split(r"[,(]| - ", plain)[0]  # o hífen só separa com espaços (preserva "Ji-Paraná")
    return " ".join(plain.split())


class RegisteredLinkPartner(AffiliatePartner):
    deal_markers = ()  # trechos (minúsculos) do nome do site, nas ofertas da fonte, que identificam este parceiro

    def registered_link(self, destination):
        # Cache curto: a listagem monta um link por hospedagem e não deve consultar o banco em cada uma.
        by_scope = cache.get_or_set(
            f"affiliate-links:{self.key}",
            lambda: {normalize(link.destination): link.url for link in AffiliateLink.objects.filter(partner=self.key, active=True)},
            timeout=60,
        )
        return by_scope.get(normalize(destination)) or by_scope.get("") or ""

    def build(self, context, offer=None):
        url = self.registered_link(context.destination)
        return BuiltLink(url if url and self.is_safe(url) else "")

    def listed_deal(self, offer):
        """Oferta deste parceiro entre os sites que a fonte listou para a hospedagem, ou None."""
        for deal in offer.extra.get("deals", []):
            if any(marker in str(deal.get("source", "")).lower() for marker in self.deal_markers):
                return deal
        return None

    def price_for(self, offer):
        """Diária que a fonte informou para ESTE parceiro, quando ele está entre os sites listados; senão None."""
        deal = self.listed_deal(offer)
        if deal is None:
            return None
        return {"price_per_night": money(deal.get("rate_per_night")), "free_cancellation": bool(deal.get("free_cancellation")),
                "source": str(deal.get("source", ""))}
