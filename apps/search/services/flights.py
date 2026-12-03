"""
Compra de um voo escolhido: vendedores e link direto, consultados só quando o usuário pede (uma chamada paga).

O Google entrega o link como um POST. O corpo fica no cache do servidor e o usuário recebe um link assinado e
temporário que abre uma página mínima para reenviar esse POST do próprio navegador.
"""

from urllib.parse import parse_qsl

from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from . import usage
from .hotels import HotelsUnavailable as Unavailable
from .hotels import _provider

SALT = "flight-booking"
TTL = 1800  # segundos de validade da consulta e dos links


def _key(offer_pk):
    return f"flight-booking:{offer_pk}"


def booking_options(offer, user):
    """{"retrieved_at", "passengers", "options": [...]}; cada opção tem `token` para o link de saída."""
    booking = offer.extra.get("booking")
    if not booking:
        raise Unavailable
    cached = cache.get(_key(offer.pk))
    if cached is None:
        provider = _provider(offer.provider, "booking_options")
        with usage.charge(user, "deals"):
            options = provider.booking_options(booking, settings.SEARCH_PROVIDER_TIMEOUT)
        cached = {"retrieved_at": timezone.now(), "passengers": offer.extra.get("passengers", 1), "options": options}
        cache.set(_key(offer.pk), cached, timeout=TTL)
    return {
        **cached,
        "options": [{**o, "token": signing.dumps([offer.pk, i], salt=SALT)} for i, o in enumerate(cached["options"])],
    }


def redirect_page(offer_pk, token):
    """HTML que envia o POST ao Google, ou None se o link venceu ou é inválido."""
    try:
        pk, index = signing.loads(token, salt=SALT, max_age=TTL)
        if pk != offer_pk:
            return None
        option = cache.get(_key(pk))["options"][index]
    except (signing.BadSignature, TypeError, ValueError, IndexError, KeyError):
        return None
    fields = format_html_join("", '<input type="hidden" name="{}" value="{}">', parse_qsl(option["body"]))
    return format_html(
        '<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="robots" content="noindex">'
        "<title>Abrindo o site de compra…</title></head><body>"
        '<p>Abrindo {}…</p><form id="f" method="post" action="{}">{}<button type="submit">Continuar</button></form>'
        '<script>document.getElementById("f").submit()</script></body></html>',
        option["seller"], option["url"], fields,
    )
