"""
Contrato comum dos provedores de pesquisa.

Para integrar uma fonte real (API oficial ou autorizada):
1. Crie uma subclasse de BaseProvider em search/providers/<categoria>/<fornecedor>.py.
2. Leia credenciais apenas de variáveis de ambiente.
3. Converta a resposta para OfferData, informando data_kind=REAL (ou ESTIMATE
   quando o fornecedor só der faixas de preço) e a unidade correta do preço.
4. Lance TemporaryProviderError em falhas transitórias (timeout, HTTP 429/5xx),
   que são repetidas com backoff, e ProviderError em falhas definitivas
   (credenciais ausentes ou inválidas, parâmetros não suportados).
5. Adicione o caminho da classe em SEARCH_PROVIDERS.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal


class ProviderError(Exception):
    """Falha definitiva de um provedor (sem credenciais, parâmetros não suportados)."""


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

    def cache_fields(self):
        """Campos que definem o resultado de um provedor (sem dados do usuário)."""
        return {
            "origin": self.origin.strip().lower(),
            "destination": self.destination.strip().lower(),
            "start_date": self.start_date.isoformat(),
            "end_date": self.end_date.isoformat(),
            "travelers": self.travelers,
            "transport_preference": self.transport_preference,
            "accommodation_type": self.accommodation_type,
            "interests": sorted(self.interests),
        }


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

    def supports(self, query: SearchQuery) -> bool:
        """Se o provedor se aplica à consulta (ex.: preferência por ônibus exclui voos)."""
        return True

    def search(self, query: SearchQuery, categories, timeout: int) -> list[OfferData]:
        raise NotImplementedError
