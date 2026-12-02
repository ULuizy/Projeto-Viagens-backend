"""
Contrato comum dos provedores de pesquisa.

Para integrar uma fonte real (API oficial ou autorizada):
1. Crie uma subclasse de HttpProvider (providers/http.py) em search/providers/<categoria>/<fornecedor>.py.
2. Leia credenciais apenas de variáveis de ambiente (settings) e declare-as em credential_settings.
   Faça as chamadas HTTP por self.get_json/self.post_json: elas aplicam timeout, retry, cota e log.
3. Converta a resposta para OfferData, informando data_kind=REAL (ou ESTIMATE
   quando o fornecedor só der faixas de preço) e a unidade correta do preço.
4. Lance TemporaryProviderError em falhas transitórias (timeout, HTTP 429/5xx),
   que são repetidas com backoff, e ProviderError em falhas definitivas
   (credenciais ausentes ou inválidas, parâmetros não suportados).
5. Registre um apelido em providers/catalog.py e inclua-o em SEARCH_PROVIDERS.

Respeite os termos do fornecedor: cache_ttl=0 quando ele proíbe guardar o conteúdo, e retention_days
quando limita por quanto tempo os dados podem ser mantidos.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal


class ProviderError(Exception):
    """
    Falha definitiva de um provedor (sem credenciais, parâmetros não suportados).

    Em recusas HTTP (4xx) do fornecedor, `status_code` e `payload` trazem a resposta dele, para o código tratar erros
    específicos (ex.: oferta expirada). Nunca exiba nem registre `payload` em logs: pode conter dados pessoais.
    """

    status_code = None
    payload = None

    @property
    def codes(self):
        """Códigos de erro do corpo da resposta, no formato {"errors": [{"code": ...}]}."""
        errors = self.payload.get("errors", []) if isinstance(self.payload, dict) else []
        return [e.get("code") for e in errors if isinstance(e, dict)]


class TemporaryProviderError(ProviderError):
    """Falha transitória (timeout, limite de requisições, erro do servidor): pode ser repetida."""


@dataclass(frozen=True)
class SearchQuery:
    origin: str
    destination: str
    start_date: date
    end_date: date
    travelers: int
    transport_preference: str = "any"
    accommodation_type: str = "any"
    interests: tuple = ()

    @classmethod
    def from_trip(cls, trip):
        return cls(
            origin=trip.origin,
            destination=trip.destination,
            start_date=trip.start_date,
            end_date=trip.end_date,
            travelers=trip.travelers,
            transport_preference=trip.transport_preference,
            accommodation_type=trip.accommodation_type,
            interests=tuple(trip.interests),
        )

    @property
    def nights(self):
        return (self.end_date - self.start_date).days

    def cache_fields(self, only=None):
        """Campos que definem o resultado de um provedor (sem dados do usuário); `only` limita aos que ele usa."""
        fields = {
            "origin": self.origin.strip().lower(),
            "destination": self.destination.strip().lower(),
            "start_date": self.start_date.isoformat(),
            "end_date": self.end_date.isoformat(),
            "travelers": self.travelers,
            "transport_preference": self.transport_preference,
            "accommodation_type": self.accommodation_type,
            "interests": sorted(self.interests),
        }
        return fields if only is None else {name: fields[name] for name in only}


@dataclass
class OfferData:
    """Formato padronizado que todo provedor deve devolver."""

    category: str
    kind: str
    title: str
    data_kind: str
    price: Decimal | None = None
    currency: str = "BRL"
    price_unit: str = "per_person"
    price_note: str = ""
    direction: str = ""
    external_id: str = ""
    description: str = ""
    rating: Decimal | None = None
    rating_count: int | None = None
    address: str = ""
    latitude: Decimal | None = None
    longitude: Decimal | None = None
    origin_name: str = ""
    destination_name: str = ""
    departure_at: datetime | None = None
    arrival_at: datetime | None = None
    duration_minutes: int | None = None
    opens_at: time | None = None
    closes_at: time | None = None
    visit_minutes: int | None = None
    cuisine: str = ""
    tags: list = field(default_factory=list)
    booking_url: str = ""
    image_url: str = ""
    extra: dict = field(default_factory=dict)


class BaseProvider:
    name = ""  # identificador estável, ex.: "demo_flights"
    label = ""  # nome exibido ao usuário
    categories = ()  # categorias de Offer.Category atendidas
    services = ()  # serviços cobertos: flight, bus, accommodation, restaurant, attraction
    is_demo = False  # provedores de demonstração só atendem serviços sem provedor real ativo
    is_fallback = False  # provedor de reserva: só roda se nenhum provedor real principal cobrir o serviço
    cache_ttl = None  # segundos de cache do resultado; None = padrão (SEARCH_CACHE_TTL); 0 = sem cache
    cache_keys = None  # campos de SearchQuery que mudam o resultado (None = todos); menos campos = mais reaproveitamento
    max_attempts = None  # tentativas por pesquisa; None = padrão (SEARCH_PROVIDER_MAX_ATTEMPTS)
    retention_days = None  # por quantos dias os termos do fornecedor permitem manter os dados
    replaced_by = ()  # nomes de provedores que, estando ativos, dispensam este (evita resultados duplicados)
    affiliate = False  # links de reserva geram comissão (exibidos como link de parceiro)

    def is_configured(self) -> bool:
        """Se as credenciais necessárias existem. Provedores não configurados são ignorados."""
        return True

    def affiliate_url(self, url: str) -> str:
        """Aplica o identificador de afiliado ao link de reserva (ponto único de monetização)."""
        return url

    def supports(self, query: SearchQuery) -> bool:
        """Se o provedor se aplica à consulta (ex.: preferência por ônibus exclui voos)."""
        return True

    def search(self, query: SearchQuery, categories, timeout: int) -> list[OfferData]:
        raise NotImplementedError
