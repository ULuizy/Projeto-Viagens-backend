"""
OSRM (https://project-osrm.org) — roteamento sobre dados do OpenStreetMap.

Aponte OSRM_URL para uma instância própria. O servidor público de demonstração (router.project-osrm.org) é só
para uso leve, aceita apenas carro e não tem garantia de disponibilidade. Dados © colaboradores do OSM (ODbL).
"""

from django.conf import settings

from .base import RouteProvider, RouteResult

PROFILES = {"drive": "driving", "walk": "walking"}


class OsrmProvider(RouteProvider):
    name = "osrm"
    label = "OpenStreetMap (OSRM)"
    credential_settings = ("OSRM_URL",)
    cache_ttl = 24 * 3600

    def compute(self, origin, destination, mode, timeout):
        self.require_configured()
        coords = f"{origin[1]},{origin[0]};{destination[1]},{destination[0]}"
        data = self.get_json(
            "route", f"{settings.OSRM_URL.rstrip('/')}/route/v1/{PROFILES[mode]}/{coords}",
            params={"overview": "false"}, timeout=timeout, attempts=1,
        )
        routes = data.get("routes") if isinstance(data, dict) else None
        if not routes:
            raise ValueError("sem rota")
        return RouteResult(int(routes[0]["distance"]), int(routes[0]["duration"]), self.name)
