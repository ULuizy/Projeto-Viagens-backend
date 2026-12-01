"""Foto do Google Places: troca a referência guardada na oferta por um link temporário da imagem."""

from django.conf import settings

from ..providers.base import ProviderError
from ..providers.google_places_base import PHOTO_NAME
from ..services import http

MEDIA_URL = "https://places.googleapis.com/v1/{name}/media"
ALLOWED_HOSTS = (".googleusercontent.com", ".ggpht.com", ".google.com")


def photo_uri(photo_name, width):
    """
    Pede ao Google o link da foto (skipHttpRedirect devolve JSON em vez de redirecionar, mantendo a
    chave no servidor). O link devolvido é temporário e não deve ser guardado.
    """
    if not PHOTO_NAME.match(photo_name) or not settings.GOOGLE_MAPS_API_KEY:
        raise ProviderError("Foto indisponível.")
    data = http.request_json(
        "google_places_photos", "photo", "GET", MEDIA_URL.format(name=photo_name),
        params={"maxWidthPx": width, "skipHttpRedirect": "true"},
        headers={"X-Goog-Api-Key": settings.GOOGLE_MAPS_API_KEY},
        attempts=1,
    )
    uri = data.get("photoUri", "") if isinstance(data, dict) else ""
    if not uri.startswith("https://") or not uri.split("/")[2].endswith(ALLOWED_HOSTS):
        raise ProviderError("Foto indisponível.")
    return uri
