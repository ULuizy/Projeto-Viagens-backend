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

from django.conf import settings
from django.core import signing
from django.urls import reverse

from ..images import google_places
from ..providers.base import ProviderError

SALT = "offer-photo"
WIDTHS = (320, 640, 960)  # larguras permitidas: limita as variações pedidas ao fornecedor
RESOLVERS = {"google_places": google_places.photo_uri}


def offer_photos(offer):
    """Fotos válidas da oferta, em ordem. Ofertas antigas só com image_url viram uma foto."""
    google = offer.provider.startswith("google_places_")
    osm = offer.provider.startswith(("osm_", "nominatim_"))
    photos = [
        p for p in offer.extra.get("photos", [])
        if ((p.get("source") == "url" and str(p.get("url", "")).startswith("https://") and not google
             and (not osm or p.get("credit") == "Wikimedia Commons"))
            or (p.get("source") in RESOLVERS and p.get("ref")))
    ]
    if not photos and offer.image_url and not (google or osm):
        photos = [{"source": "url", "url": offer.image_url, "credit": "", "credit_url": ""}]
    return photos


def signed_photo_path(offer, index):
    token = signing.dumps(offer.pk, salt=SALT)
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
    try:
        return signing.loads(token, salt=SALT, max_age=settings.PROVIDER_PHOTO_URL_TTL) == offer_id
    except signing.BadSignature:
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
