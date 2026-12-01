"""
Google Routes API — computeRoutes (https://developers.google.com/maps/documentation/routes).

Pede só distância e duração (field mask mínimo) e usa TRAFFIC_UNAWARE no carro, o nível de menor custo.
Sem cache: os termos do Google limitam guardar o conteúdo.
"""

from django.conf import settings

from .base import RouteProvider, RouteResult

URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
TRAVEL_MODES = {"drive": "DRIVE", "walk": "WALK"}


class GoogleRoutesProvider(RouteProvider):
    name = "google_routes"
    label = "Google Maps (Routes)"
    credential_settings = ("GOOGLE_MAPS_API_KEY",)
    cache_ttl = 0

    def compute(self, origin, destination, mode, timeout):
        self.require_configured()

        def waypoint(point):
            return {"location": {"latLng": {"latitude": float(point[0]), "longitude": float(point[1])}}}

        body = {
            "origin": waypoint(origin), "destination": waypoint(destination),
            "travelMode": TRAVEL_MODES[mode], "languageCode": "pt-BR", "units": "METRIC",
        }
        if mode == "drive":
            body["routingPreference"] = "TRAFFIC_UNAWARE"
        data = self.post_json(
            "compute_routes", URL, json=body, timeout=timeout, attempts=1,
            headers={"X-Goog-Api-Key": settings.GOOGLE_MAPS_API_KEY, "X-Goog-FieldMask": "routes.duration,routes.distanceMeters"},
        )
        routes = data.get("routes") if isinstance(data, dict) else None
        if not routes:
            raise ValueError("sem rota")
        return RouteResult(int(routes[0].get("distanceMeters", 0)), int(float(routes[0]["duration"].rstrip("s"))), self.name)
