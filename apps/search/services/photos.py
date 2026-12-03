"""
Fotos das ofertas (galeria de 1 a PLACE_PHOTOS_MAX por lugar).

Cada oferta guarda `extra["photos"]`, uma lista de fotos de dois tipos:
- `{"source": "url", "url": "https://...", "credit", "credit_url"}`: URL pública (ex.: Wikimedia Commons), servida
  direto ao navegador;
- `{"source": "google_places", "ref": "places/.../photos/...", "credit", "credit_url"}`: referência de uma API que
  exige chave. A API devolve um link assinado e temporário para /api/v1/offers/{id}/photo/?i=<índice>; ao abri-lo, o
  backend pede o link da imagem ao fornecedor (com a chave, que nunca sai do servidor) e redireciona. Assim o navegador
  carrega a foto direto do fornecedor, sem cópia nossa (os termos do Google não permitem guardar a imagem) e sem custo
  para fotos que ninguém vê.
"""

import time

from django.conf import settings
from django.core import signing
from django.urls import reverse

from ..images import google_places, wikimedia
from ..providers.base import ProviderError

SALT = "offer-photo"
WIDTHS = (320, 640, 960)  # larguras permitidas: limita as variações pedidas ao fornecedor
RESOLVERS = {"google_places": google_places.photo_uri}


def offer_photos(offer):
    """Fotos válidas da oferta, em ordem. Ofertas antigas só com image_url viram uma foto."""
    google = offer.provider.startswith("google_places_")
    osm = offer.provider.startswith(("osm_", "nominatim_"))
    def usable(photo):
        if photo.get("source") in RESOLVERS:
            return bool(photo.get("ref"))
        if photo.get("source") != "url" or not str(photo.get("url", "")).startswith("https://"):
            return False
        # Lugares do Google e do OpenStreetMap só recebem foto por URL do Wikimedia Commons (licença conferida).
        if not (google or osm):
            return True
        from_tag = photo.get("credit") == "Wikimedia Commons" and photo["url"].startswith(f"{wikimedia.COMMONS}/wiki/")
        return from_tag or str(photo.get("credit_url", "")).startswith(f"{wikimedia.COMMONS}/wiki/")

    photos = [p for p in offer.extra.get("photos", []) if usable(p)]
    if not photos and offer.image_url and not (google or osm):
        photos = [{"source": "url", "url": offer.image_url, "credit": "", "credit_url": ""}]
    return photos


def mark_deferred(offers):
    """Em listas, só as primeiras LIST_PAID_PHOTOS fotos que custam consulta carregam sozinhas (`defer_image`)."""
    paid = 0
    for offer in offers:
        entries = offer_photos(offer)
        costs = bool(entries) and entries[0]["source"] in RESOLVERS
        paid += costs
        offer.defer_image = costs and paid > settings.LIST_PAID_PHOTOS
    return offers


def _window():
    return int(time.time() // settings.PROVIDER_PHOTO_URL_TTL)


def photo_token(offer_id):
    """
    Assinatura estável dentro de uma janela de PROVIDER_PHOTO_URL_TTL: a mesma foto mantém a mesma URL a cada
    listagem, e o navegador usa o próprio cache em vez de pedir (e pagar) a foto outra vez.
    """
    return signing.Signer(salt=SALT).sign(f"{offer_id}.{_window()}")


def signed_photo_path(offer, index):
    token = photo_token(offer.pk)
    return f"{reverse('offer-photo', args=[offer.pk])}?t={token}&i={index}"


def photo_entries(offer, request=None):
    """Lista `images` da API: URL final (pública ou assinada), crédito e link do crédito."""
    entries = []
    for index, photo in enumerate(offer_photos(offer)):
        url = photo["url"] if photo["source"] == "url" else signed_photo_path(offer, index)
        if photo["source"] != "url" and request is not None:
            url = request.build_absolute_uri(url)
        entries.append({"url": url, "credit": photo.get("credit", ""), "credit_url": photo.get("credit_url", "")})
    return entries


def token_is_valid(token, offer_id):
    """Válido na janela em que foi gerado e na seguinte."""
    if settings.PROVIDER_PHOTO_URL_TTL <= 0:
        return False
    try:
        pk, window = signing.Signer(salt=SALT).unsign(token).split(".")
        return int(pk) == offer_id and _window() - int(window) in (0, 1)
    except (signing.BadSignature, ValueError):
        return False


def clamp_width(value):
    try:
        wanted = int(value)
    except (TypeError, ValueError):
        wanted = WIDTHS[1]
    return next((w for w in WIDTHS if w >= wanted), WIDTHS[-1])


def resolve_photo_uri(offer, index, width):
    """Link temporário da imagem no fornecedor; ProviderError se a foto não existir ou não for de API."""
    photos = offer_photos(offer)
    if not 0 <= index < len(photos):
        raise ProviderError("Foto inexistente.")
    photo = photos[index]
    resolver = RESOLVERS.get(photo["source"])
    if resolver is None:
        raise ProviderError("Foto sem fornecedor de API.")
    return resolver(photo["ref"], width)
