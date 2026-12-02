"""
Completa com o Wikimedia Commons (gratuito) as fotos dos lugares do OpenStreetMap e das atrações do Google sem foto.

Roda dentro desses provedores, depois de montar as ofertas. Fotos são opcionais: qualquer falha é
ignorada e nunca derruba a pesquisa. Limites de custo/tempo: no máximo WIKIMEDIA_LOOKUPS_PER_SEARCH lugares por
pesquisa (1 chamada cada, com cota diária própria) e cache de 7 dias por lugar.
"""

import hashlib
import logging

from django.conf import settings
from django.core.cache import cache

from ..images import wikimedia
from ..providers.base import ProviderError
from . import geocoding

logger = logging.getLogger(__name__)
CACHE_SECONDS = 7 * 24 * 3600


def _key(offer):
    category = offer.extra.get("commons_category", "")
    where = f"{float(offer.latitude):.4f},{float(offer.longitude):.4f}" if offer.latitude is not None else ""
    raw = f"{category}|{where}|{offer.title.lower()}|{settings.PLACE_PHOTOS_MAX}"
    return "place-photos:v2:" + hashlib.sha256(raw.encode()).hexdigest()


def _lookup(offer, missing, user_agent):
    found = []
    category = offer.extra.get("commons_category")
    if category:
        found += wikimedia.category_photos(category, missing, user_agent)
    if len(found) < missing and offer.category == "attraction" and offer.latitude is not None:
        found += wikimedia.photos_near(offer.latitude, offer.longitude, offer.title, missing - len(found), user_agent)
    return found


def enrich(offers):
    """Acrescenta até PLACE_PHOTOS_MAX fotos por oferta (OfferData), mexendo em `extra["photos"]` e `image_url`."""
    if not (settings.WIKIMEDIA_PHOTOS and settings.OSM_CONTACT):
        return
    user_agent, budget = geocoding.osm_user_agent(), settings.WIKIMEDIA_LOOKUPS_PER_SEARCH
    for offer in offers:
        photos = offer.extra.setdefault("photos", [])
        missing = settings.PLACE_PHOTOS_MAX - len(photos)
        if missing <= 0 or not (offer.extra.get("commons_category") or offer.category == "attraction"):
            continue
        key = _key(offer)
        found = cache.get(key)
        if found is None:
            if budget <= 0:
                continue
            budget -= 1
            try:
                found = _lookup(offer, missing, user_agent)
            except (ProviderError, ValueError, KeyError, TypeError):
                logger.info("Sem fotos extras para %s", offer.title, exc_info=True)
                continue
            cache.set(key, found, timeout=CACHE_SECONDS)
        known = {p.get("url") for p in photos}
        photos += [p for p in found if p["url"] not in known][:missing]
        if photos and not offer.image_url:
            offer.image_url = next((p["url"] for p in photos if p.get("source") == "url"), "")
