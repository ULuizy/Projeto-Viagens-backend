"""
Parceiro cujo link rastreado é gerado pelo próprio programa e copiado pelo usuário para o `.env`/admin.

Serve para qualquer parceiro que não documente uma forma de montar links por código (é o caso do Expedia Group Travel
Creator Program): o sistema não inventa parâmetros de rastreamento. Duas fontes de link, nesta ordem:

1. **Modelo** (`template_setting`, uma variável de ambiente): URL copiada do painel do parceiro com marcadores
   `{destination}`, `{check_in}`, `{check_out}`, `{guests}`, `{hotel_name}` e `{nights}` no lugar dos valores variáveis.
   Os valores entram codificados. Se o modelo tiver `{hotel_name}`, o link identifica o estabelecimento.
   Quando o link do programa carrega a página de destino dentro de um parâmetro (como `landingPage=`), use o marcador
   `{landing}` no modelo principal e descreva a página no modelo de `landing_setting`: ela é montada com os valores
   (codificados como em uma URL) e depois codificada de novo ao entrar no parâmetro, como o próprio programa faz.
   Os identificadores de rastreamento ficam literais no modelo principal e nunca são alterados.
2. **Links cadastrados** no admin (`AffiliateLink`): um por destino e um geral. Nunca identificam o estabelecimento
   nem levam datas e hóspedes.

Marcador desconhecido, URL que não seja https ou nenhum link configurado = sem botão.

**Trava (`AFFILIATE_DYNAMIC_LINKS`, padrão False):** os Termos do Expedia Group Creator & Affiliate Program (16.2 e 16.2.1)
restringem a modificação de links gerados pelas ferramentas oficiais sem autorização. Enquanto a trava estiver
desligada, o modelo é ignorado e só valem os links cadastrados no admin, devolvidos sem qualquer alteração (inclusive
`landingPage`, `camref`, `creativeref` e `adref`). A geração dinâmica fica pronta para ligar após autorização por escrito.
"""

import re
import unicodedata
from urllib.parse import quote, quote_plus

from django.conf import settings
from django.core.cache import cache

from ..models import AffiliateLink
from .base import AffiliatePartner, BuiltLink, LinkContext, money

PLACEHOLDER = re.compile(r"\{(\w+)\}")
FIELDS = ("destination", "city", "check_in", "check_out", "guests", "hotel_name", "nights")
LANDING = "landing"  # só no modelo principal: a página de destino (landingPage), montada pelo modelo `landing_setting`


def normalize(text):
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    plain = re.split(r"[,(\-]", plain)[0]
    return " ".join(plain.split())


class TemplateLinkPartner(AffiliatePartner):
    template_setting = ""  # nome da setting com o modelo de link
    landing_setting = ""  # nome da setting com o modelo da página de destino (opcional)
    deal_markers = ()  # trechos (minúsculos) do nome do site, nas ofertas da fonte, que identificam este parceiro

    @property
    def template(self):
        return getattr(settings, self.template_setting, "") if self.template_setting else ""

    @property
    def landing_template(self):
        return getattr(settings, self.landing_setting, "") if self.landing_setting else ""

    def identifies_property(self):
        return "hotel_name" in PLACEHOLDER.findall(self.template + self.landing_template)

    def values(self, context: LinkContext):
        return {
            "destination": context.destination, "city": re.split(r"[,(]", context.destination)[0].strip(),
            "check_in": context.check_in.isoformat(),
            "check_out": context.check_out.isoformat(), "guests": str(context.guests),
            "hotel_name": context.hotel_name, "nights": str(context.nights),
        }

    def from_template(self, context):
        template = self.template
        names = set(PLACEHOLDER.findall(template))
        if not template or not names <= set(FIELDS) | {LANDING}:
            return ""  # sem modelo ou marcador desconhecido: configuração errada, melhor sem botão do que link quebrado
        values = self.values(context)
        if LANDING in names:
            landing = self.landing_template
            if not landing or not set(PLACEHOLDER.findall(landing)) <= set(FIELDS):
                return ""
            values[LANDING] = PLACEHOLDER.sub(lambda m: quote_plus(values[m.group(1)]), landing)
        return PLACEHOLDER.sub(lambda m: quote(values[m.group(1)], safe=""), template)

    def from_registered_links(self, context):
        # Cache curto: a listagem monta um link por hospedagem e não deve consultar o banco em cada uma.
        by_scope = cache.get_or_set(
            f"affiliate-links:{self.key}",
            lambda: {normalize(link.destination): link.url for link in AffiliateLink.objects.filter(partner=self.key, active=True)},
            timeout=60,
        )
        return by_scope.get(normalize(context.destination)) or by_scope.get("") or ""

    def listed_deal(self, offer):
        """Oferta deste parceiro entre os sites que a fonte listou para a hospedagem, ou None."""
        for deal in offer.extra.get("deals", []):
            if any(marker in str(deal.get("source", "")).lower() for marker in self.deal_markers):
                return deal
        return None

    def build(self, context, offer=None):
        # Trava dos Termos do programa: sem autorização por escrito, nenhum link oficial é modificado.
        url = self.from_template(context) if settings.AFFILIATE_DYNAMIC_LINKS else ""
        exact = bool(url) and self.identifies_property() and (offer is None or self.listed_deal(offer) is not None)
        url = url or self.from_registered_links(context)
        return BuiltLink(url if url and self.is_safe(url) else "", exact and bool(url))

    def price_for(self, offer):
        """Diária que a fonte informou para ESTE parceiro, quando ele está entre os sites listados; senão None."""
        deal = self.listed_deal(offer)
        if deal is None:
            return None
        return {"price_per_night": money(deal.get("rate_per_night")), "free_cancellation": bool(deal.get("free_cancellation")),
                "source": str(deal.get("source", ""))}
