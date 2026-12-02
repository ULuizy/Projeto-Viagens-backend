"""
Contrato dos parceiros de afiliados.

Um parceiro transforma uma oferta (e os dados da viagem) em um link de reserva rastreável. Para adicionar outro
(Booking.com, ClickBus, Viator, Hoteis.com...):
1. Crie `partners/<parceiro>.py`. Se o programa só entrega links gerados no painel, estenda `TemplateLinkPartner`
   (`template.py`) e informe a setting do modelo; se documentar um formato de URL, estenda `AffiliatePartner` e
   implemente `build`, usando somente o formato documentado. Nunca invente parâmetros de rastreamento.
2. Registre a classe em `partners/__init__.py` (REGISTRY).
3. Habilite pelo `.env`: AFFILIATE_PARTNERS=hoteis_com,<parceiro>. Identificadores e modelos de link ficam em
   variáveis de ambiente (config/settings/base.py) e nunca no código.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from urllib.parse import urlparse

from django.conf import settings


@dataclass(frozen=True)
class BuiltLink:
    """Link montado. `exact`: leva à hospedagem específica (e o parceiro a lista); senão é uma consulta no destino."""

    url: str
    exact: bool = False


@dataclass(frozen=True)
class LinkContext:
    """Dados da viagem e da oferta que o parceiro pode levar para o link, quando o programa suportar."""

    destination: str
    check_in: date
    check_out: date
    guests: int
    hotel_name: str = ""

    @property
    def nights(self):
        return max((self.check_out - self.check_in).days, 1)


class AffiliatePartner:
    key = ""  # identificador estável (usado no .env, no admin e nos links assinados)
    label = ""  # nome exibido ao usuário, ex.: "Hoteis.com"
    categories = ()  # categorias de Offer.Category atendidas
    disclosure = ""  # aviso de comissão exibido junto ao botão

    def is_enabled(self):
        return self.key in settings.AFFILIATE_PARTNERS

    def build(self, context: LinkContext, offer=None) -> BuiltLink:
        """Link de reserva rastreável (url vazia se o parceiro não estiver configurado para este caso)."""
        raise NotImplementedError

    def build_url(self, context: LinkContext) -> str:
        return self.build(context).url

    def price_for(self, offer):
        """
        Preço que a própria fonte informou para ESTE parceiro, ou None. Nunca use o preço de outro site no
        lugar dele: a interface mostra o preço do parceiro só quando a fonte o trouxe.
        """
        return None

    def is_safe(self, url):
        """Só https com domínio; o destino do redirecionamento nunca é montado a partir de dados do usuário."""
        parsed = urlparse(url)
        return parsed.scheme == "https" and bool(parsed.hostname) and not parsed.username


def money(value):
    return Decimal(str(value)) if value not in (None, "") else None
