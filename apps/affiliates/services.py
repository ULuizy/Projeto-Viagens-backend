"""Links de reserva de parceiros: montagem, links assinados de saída e registro de cliques."""

from urllib.parse import urlparse

from django.conf import settings
from django.core import signing
from django.db.models import Count
from django.urls import reverse

from .models import AffiliateClick, AffiliateLink
from .partners import REGISTRY, enabled_partners, get_partner
from .partners.base import LinkContext
from .partners.registered import RegisteredLinkPartner, normalize

SALT = "affiliate-go"


def context_for(offer):
    trip = offer.trip
    return LinkContext(
        destination=trip.destination, check_in=trip.start_date, check_out=trip.end_date,
        guests=trip.travelers, hotel_name=offer.title,
    )


def target_link(partner, offer):
    return partner.build(context_for(offer), offer)


def target_url(partner, offer):
    return target_link(partner, offer).url


def signed_path(offer, partner, user=None):
    """Caminho público e temporário que registra o clique e redireciona; evita expor o link montado na listagem."""
    payload = {"o": offer.pk, "p": partner.key, "u": user.pk if user is not None and user.is_authenticated else None}
    return reverse("affiliate-go", args=[signing.dumps(payload, salt=SALT)])


def read_token(token):
    try:
        data = signing.loads(token, salt=SALT, max_age=settings.AFFILIATE_LINK_TTL)
        return int(data["o"]), str(data["p"]), data.get("u")
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        return None


def booking_links(offer, user=None, request=None):
    """
    Botões de reserva de parceiros para a oferta: [{partner, label, url, price_per_night, ...}].

    O preço só aparece quando a fonte informou o preço DAQUELE parceiro; nunca o de outro site.
    """
    links = []
    for partner in enabled_partners(offer.category):
        built = target_link(partner, offer)
        if not built.url:
            continue
        url = signed_path(offer, partner, user)
        listed = partner.price_for(offer)
        # Preço só ao lado de um link que leva à hospedagem listada pelo próprio parceiro; nunca o de outro site.
        deal = listed if settings.AFFILIATE_SHOW_PRICES and built.exact else None
        links.append({
            "partner": partner.key, "label": partner.label,
            "url": request.build_absolute_uri(url) if request is not None else url,
            "matches_property": built.exact,
            "listed_source": listed["source"] if listed else "",
            "price_per_night": deal["price_per_night"] if deal else None,
            "free_cancellation": deal["free_cancellation"] if deal else False,
            "disclosure": partner.disclosure,
        })
    return links


def record_click(partner, offer, url, user_id=None):
    AffiliateClick.objects.create(
        partner=partner.key, offer=offer, offer_title=offer.title[:200], user_id=user_id,
        target_host=(urlparse(url).hostname or "")[:120],
    )


def resolve_click(token):
    """(parceiro, oferta, link, id do usuário) do token, ou None se inválido, expirado ou sem link."""
    from apps.search.models import Offer

    parsed = read_token(token)
    if parsed is None:
        return None
    offer_id, key, user_id = parsed
    partner = get_partner(key)
    offer = Offer.objects.select_related("trip").filter(pk=offer_id).first()
    if partner is None or offer is None or offer.category not in partner.categories:
        return None
    url = target_url(partner, offer)
    return (partner, offer, url, user_id) if url else None


def destinations_without_link(limit=50):
    """
    Destinos mais pesquisados que ainda não têm link próprio, por parceiro de links cadastrados:
    [{partner, destination, searches, clicks}]. Só totais por destino, sem dados de usuários.
    """
    from apps.search.models import SearchJob

    searches, names = {}, {}
    for row in SearchJob.objects.values("trip__destination").order_by().annotate(n=Count("id")):
        key = normalize(row["trip__destination"])
        searches[key] = searches.get(key, 0) + row["n"]
        names.setdefault(key, row["trip__destination"])
    rows = []
    for partner in (p for p in REGISTRY.values() if isinstance(p, RegisteredLinkPartner)):
        covered = {normalize(d) for d in AffiliateLink.objects.filter(partner=partner.key, active=True).values_list("destination", flat=True)}
        clicks = {}
        for row in (AffiliateClick.objects.filter(partner=partner.key, offer__isnull=False)
                    .values("offer__trip__destination").order_by().annotate(n=Count("id"))):
            key = normalize(row["offer__trip__destination"])
            clicks[key] = clicks.get(key, 0) + row["n"]
        rows += [
            {"partner": partner.label, "destination": names[key], "searches": total, "clicks": clicks.get(key, 0)}
            for key, total in searches.items() if key and key not in covered
        ]
    rows.sort(key=lambda r: (-r["searches"], -r["clicks"], r["destination"]))
    return rows[:limit]
