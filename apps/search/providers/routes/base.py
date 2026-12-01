"""
Contrato dos provedores de rotas (distância e tempo de deslocamento entre dois pontos).

Mesma lógica dos provedores de ofertas: um por fornecedor, habilitados em ROUTING_PROVIDERS, com cota,
log e cache próprios. Para adicionar outro serviço de roteamento, crie a subclasse e registre em
services/routing.py.
"""

from dataclasses import dataclass

from ..http import HttpProvider

MODES = ("drive", "walk")


@dataclass(frozen=True)
class RouteResult:
    distance_m: int
    duration_s: int
    provider: str
    estimated: bool = False  # True = estimativa em linha reta, não rota real


class RouteProvider(HttpProvider):
    def compute(self, origin, destination, mode, timeout) -> RouteResult:
        """origin/destination = (latitude, longitude)."""
        raise NotImplementedError

    def ping(self, timeout):
        self.compute((-12.9714, -38.5014), (-12.9777, -38.5016), "drive", timeout)
