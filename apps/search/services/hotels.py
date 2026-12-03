"""
Hospedagens sob demanda: comparação de preços de uma propriedade e próximas páginas da pesquisa.

Cada operação custa uma chamada à fonte, então só acontece quando o usuário pede, respeita a cota diária
(`services/http.py`) e, na comparação, reaproveita o resultado pelo TTL de cache do fornecedor.
"""

import hashlib
import json

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from ..models import Offer
from ..providers.base import ProviderError, SearchQuery
from ..providers.registry import get_providers
from . import usage
from .offers import build_offer


class HotelsUnavailable(Exception):
    """Não há o que consultar (oferta ou fonte sem esse recurso)."""


class LoadInProgress(Exception):
    """Já há uma próxima página sendo carregada para a pesquisa."""


def _provider(name, method):
    provider = next((p for p in get_providers() if p.name == name), None)
    if provider is None or not hasattr(provider, method):
        raise HotelsUnavailable
    return provider


def compare_prices(offer, user):
    """(data da consulta, [{source, rate_per_night, free_cancellation, url}]). Não grava na oferta."""
    if offer.category != Offer.Category.ACCOMMODATION or not offer.external_id:
        raise HotelsUnavailable
    provider = _provider(offer.provider, "compare_prices")
    query = SearchQuery.from_trip(offer.trip)
    fields = {**query.cache_fields(provider.cache_keys), "property": offer.external_id}
    key = "hotel-deals:" + hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()
    cached = cache.get(key)
    if cached:
        return cached
    with usage.charge(user, "deals"):  # resultado em cache não chega aqui: não desconta
        result = (timezone.now(), provider.compare_prices(query, offer.external_id, settings.SEARCH_PROVIDER_TIMEOUT))
    if provider.cache_ttl:
        cache.set(key, result, timeout=provider.cache_ttl)
    return result


def next_page_record(job):
    """Registro da fonte que ainda tem mais resultados nesta pesquisa, ou None."""
    if not job.is_finished:
        return None
    return next(
        (r for r in job.provider_results if r.get("next_page") and r.get("pages", 1) < settings.SEARCH_HOTEL_MAX_PAGES),
        None,
    )


def load_more(job, user):
    """Acrescenta a próxima página de hospedagens à pesquisa, sem repetir as já listadas."""
    lock = f"hotels-more:{job.pk}"
    if not cache.add(lock, 1, timeout=60):
        raise LoadInProgress
    try:
        job.refresh_from_db()
        record = next_page_record(job)
        if record is None:
            raise HotelsUnavailable
        provider = _provider(record["provider"], "search_page")
        with usage.charge(user, "deals"):
            page = provider.search_page(
                SearchQuery.from_trip(job.trip), record["next_page"], settings.SEARCH_PROVIDER_TIMEOUT
            )
        retrieved_at = timezone.now()
        listed = {title.lower() for title in job.trip.offers.filter(provider=provider.name).values_list("title", flat=True)}
        offers = []
        for item in page:
            offer = build_offer(job.trip, job, provider, item, retrieved_at)
            if offer.title.lower() not in listed:
                listed.add(offer.title.lower())
                offers.append(offer)
        Offer.objects.bulk_create(offers)
        record["next_page"] = page.next_page_token
        record["pages"] = record.get("pages", 1) + 1
        record["count"] += len(offers)
        job.offers_count = sum(r["count"] for r in job.provider_results)
        job.save(update_fields=["provider_results", "offers_count"])
        return job
    except (ValueError, TypeError, KeyError, ArithmeticError) as exc:
        raise ProviderError("Resposta inválida da fonte.") from exc
    finally:
        cache.delete(lock)
