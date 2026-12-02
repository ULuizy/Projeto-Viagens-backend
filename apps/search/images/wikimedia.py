"""
Fotos do Wikimedia Commons (gratuitas, sem chave): https://commons.wikimedia.org/w/api.php

Três caminhos, do mais para o menos preciso:
1. tag `wikimedia_commons=File:...` (ou `image=`) do OpenStreetMap: a foto do próprio lugar, sem chamada à API;
2. tag `wikimedia_commons=Category:...`: arquivos da categoria do lugar (1 chamada);
3. só para atrações: arquivos geolocalizados a poucos metros **cujo título cita o nome do lugar** (1 chamada). Sem
   citar o nome, a foto é descartada: preferimos nenhuma foto a uma foto de outro lugar.

Cada foto traz autor e licença (CC/domínio público) do Commons, exibidos como crédito.
"""

import re
import unicodedata
from urllib.parse import quote, unquote, urlparse

from ..services import http

COMMONS = "https://commons.wikimedia.org"
API = f"{COMMONS}/w/api.php"
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
INFO = {
    "prop": "imageinfo", "iiprop": "url|mime|extmetadata", "iiurlwidth": 800,
    "iiextmetadatafilter": "Artist|LicenseShortName", "format": "json", "formatversion": 2,
}


# Licenças que permitem uso comercial com atribuição: CC0, domínio público, CC BY e CC BY-SA. NC, ND, uso aceitável e
# licença não informada ficam de fora.
FREE_LICENSE = re.compile(r"^(cc0( 1\.0)?|public domain|pd([ -].*)?|cc[ -]by([ -]sa)?([ -]\d(\.\d)?)?( [a-z]{2,})?)$", re.IGNORECASE)
RESTRICTED = re.compile(r"\b(nc|nd)\b", re.IGNORECASE)


def is_free_license(name):
    return bool(FREE_LICENSE.match(name)) and not RESTRICTED.search(name)


def _photo(url, credit, credit_url):
    return {"source": "url", "url": url, "credit": credit[:120], "credit_url": credit_url}


def file_name_from_tags(tags):
    ref = tags.get("wikimedia_commons", "")
    if ref.startswith("File:"):
        return ref[len("File:"):].strip()
    parsed = urlparse(tags.get("image", ""))
    if parsed.hostname == "commons.wikimedia.org" and parsed.path.startswith("/wiki/File:"):
        return unquote(parsed.path[len("/wiki/File:"):]).strip()
    return ""


def category_from_tags(tags):
    ref = tags.get("wikimedia_commons", "")
    return ref[len("Category:"):].strip() if ref.startswith("Category:") else ""


def commons_photo(tags, width=800):
    """Foto direta da tag do OSM (sem chamada à API), ou None."""
    name = file_name_from_tags(tags).replace(" ", "_")
    if not name:
        return None
    return _photo(
        f"{COMMONS}/wiki/Special:FilePath/{quote(name, safe='')}?width={int(width)}",
        "Wikimedia Commons", f"{COMMONS}/wiki/File:{quote(name, safe='')}",
    )


def _strip(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html or "")).strip()


def _from_page(page):
    info = (page.get("imageinfo") or [{}])[0]
    if info.get("mime") not in IMAGE_TYPES or not info.get("thumburl", "").startswith("https://"):
        return None
    meta = info.get("extmetadata") or {}
    artist = _strip((meta.get("Artist") or {}).get("value")) or "Autor desconhecido"
    license_name = _strip((meta.get("LicenseShortName") or {}).get("value"))
    if not is_free_license(license_name):
        return None
    credit = f"{artist} / Wikimedia Commons ({license_name})"
    return _photo(info["thumburl"], credit, info.get("descriptionurl", ""))


def _query(operation, params, user_agent):
    data = http.request_json(
        "wikimedia_commons", operation, "GET", API, params={**INFO, "action": "query", **params},
        headers={"User-Agent": user_agent}, attempts=1, timeout=8,
    )
    pages = (data.get("query") or {}).get("pages", []) if isinstance(data, dict) else []
    return sorted(pages, key=lambda p: p.get("index", 0))


def category_photos(category, limit, user_agent):
    pages = _query("category", {
        "generator": "categorymembers", "gcmtitle": f"Category:{category}", "gcmtype": "file", "gcmlimit": limit + 3,
    }, user_agent)
    return [p for p in map(_from_page, pages) if p][:limit]


def _words(text):
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return {w for w in re.findall(r"[a-z0-9]+", plain) if len(w) > 3}


def photos_near(latitude, longitude, name, limit, user_agent, radius=60):
    """Arquivos geolocalizados perto do ponto cujo título cita o nome inteiro do lugar (uma palavra só não basta)."""
    wanted = _words(name)
    if not wanted:
        return []
    pages = _query("geosearch", {
        "generator": "geosearch", "ggscoord": f"{latitude}|{longitude}", "ggsradius": radius, "ggsnamespace": 6,
        "ggslimit": 15,
    }, user_agent)
    matching = [p for p in pages if wanted <= _words(p.get("title", ""))]
    return [p for p in map(_from_page, matching) if p][:limit]
