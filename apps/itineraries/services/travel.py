"""Estimativa simples de deslocamento entre dois locais."""

import math

DEFAULT_TRAVEL_MINUTES = 30  # quando a localização de algum dos pontos é desconhecida
URBAN_SPEED_KMH = 20  # velocidade média urbana estimada (trânsito, caminhada e espera)
FIXED_OVERHEAD_MINUTES = 10


def distance_km(a, b):
    """Distância em linha reta (haversine) entre duas ofertas com coordenadas, ou None."""
    if None in (a.latitude, a.longitude, b.latitude, b.longitude):
        return None
    lat1, lon1, lat2, lon2 = map(math.radians, map(float, (a.latitude, a.longitude, b.latitude, b.longitude)))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def travel_minutes(a, b):
    """Minutos estimados de deslocamento de a até b (estimativa, não rota real)."""
    if a is None or b is None:
        return DEFAULT_TRAVEL_MINUTES
    km = distance_km(a, b)
    if km is None:
        return DEFAULT_TRAVEL_MINUTES
    return round(km / URBAN_SPEED_KMH * 60) + FIXED_OVERHEAD_MINUTES
