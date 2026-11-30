"""Criação e execução das pesquisas assíncronas (SearchJob)."""

import logging
import time

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.notifications.services import notify_search_finished

from ..models import Offer, SearchJob
from ..providers.base import ProviderError, SearchQuery, TemporaryProviderError
from ..providers.registry import get_providers
from . import cache
from .offers import build_offer, replace_provider_offers

logger = logging.getLogger(__name__)


def start_search(trip, categories=None):
    """Cria a pesquisa e agenda a execução no Celery após o commit da transação."""
    from ..tasks import run_search_job  # import tardio evita ciclo tasks -> services

    job = SearchJob.objects.create(trip=trip, categories=sorted(set(categories or Offer.Category.values)))
    transaction.on_commit(lambda: run_search_job.delay(job.pk))
    return job


def execute_search_job(job_id):
    """
    Executa a pesquisa em todos os provedores das categorias pedidas.

    Idempotente: pesquisas já finalizadas são ignoradas, e reexecuções substituem
    os resultados de cada provedor sem duplicar. O estado é gravado após cada
    provedor, permitindo ao frontend exibir resultados parciais.
    """
    job = SearchJob.objects.select_related("trip").filter(pk=job_id).first()
    if job is None or job.is_finished:
        return job

    job.status = SearchJob.Status.RUNNING
    job.started_at = job.started_at or timezone.now()
    job.provider_results = []
    job.save(update_fields=["status", "started_at", "provider_results"])

    query = SearchQuery.from_trip(job.trip)
    categories = set(job.categories)
    for provider in get_providers():
        provider_categories = categories.intersection(provider.categories)
        if not provider_categories:
            continue
        if not provider.supports(query):
            _record(job, provider, provider_categories, "skipped", message="Não se aplica às preferências.")
            continue
        _run_provider(job, provider, query, provider_categories)

    finish_job(job)
    return job


def _run_provider(job, provider, query, categories):
    key = cache.cache_key(provider, query, categories)
    cached = cache.get_cached(key)
    try:
        if cached:
            retrieved_at, items = cached
        else:
            items = _call_with_retries(provider, query, categories)
            retrieved_at = timezone.now()
        offers = [
            build_offer(job.trip, job, provider, item, retrieved_at)
            for item in items
            if item.category in categories
        ]
    except ProviderError as exc:
        logger.warning("Provedor %s falhou: %s", provider.name, exc)
        _record(job, provider, categories, "error", message=str(exc) or "Fonte indisponível no momento.")
        return
    except (ValueError, TypeError, KeyError, ArithmeticError):
        logger.exception("Resposta inválida do provedor %s", provider.name)
        _record(job, provider, categories, "error", message="Resposta inválida da fonte.")
        return

    if not cached:
        cache.set_cached(key, retrieved_at, items)
    replace_provider_offers(job.trip, job, provider, categories, offers)
    _record(job, provider, categories, "ok", count=len(offers), cached=bool(cached))


def _call_with_retries(provider, query, categories):
    """Repete falhas transitórias com backoff exponencial e número limitado de tentativas."""
    attempts = max(settings.SEARCH_PROVIDER_MAX_ATTEMPTS, 1)
    for attempt in range(1, attempts + 1):
        try:
            return provider.search(query, categories, timeout=settings.SEARCH_PROVIDER_TIMEOUT)
        except (TemporaryProviderError, TimeoutError, ConnectionError) as exc:
            if attempt == attempts:
                raise TemporaryProviderError("Fonte indisponível ou sem resposta.") from exc
            time.sleep(settings.SEARCH_PROVIDER_BACKOFF_SECONDS * 2 ** (attempt - 1))
    return []


def _record(job, provider, categories, status, count=0, cached=False, message=""):
    job.provider_results.append(
        {
            "provider": provider.name,
            "label": provider.label,
            "categories": sorted(categories),
            "status": status,
            "count": count,
            "cached": cached,
            "message": message,
        }
    )
    job.offers_count = sum(r["count"] for r in job.provider_results)
    job.save(update_fields=["provider_results", "offers_count"])


def finish_job(job, message=""):
    statuses = {r["status"] for r in job.provider_results}
    if "error" in statuses:
        job.status = SearchJob.Status.PARTIAL if "ok" in statuses else SearchJob.Status.FAILED
    else:
        job.status = SearchJob.Status.COMPLETED
    job.message = message[:255]
    job.finished_at = timezone.now()
    job.save(update_fields=["status", "message", "finished_at"])
    notify_search_finished(job)


def fail_job(job_id, message):
    """Encerra uma pesquisa interrompida (ex.: tempo limite da tarefa), mantendo o que já foi salvo."""
    job = SearchJob.objects.filter(pk=job_id).first()
    if job and not job.is_finished:
        job.status = SearchJob.Status.PARTIAL if job.offers_count else SearchJob.Status.FAILED
        job.message = message[:255]
        job.finished_at = timezone.now()
        job.save(update_fields=["status", "message", "finished_at"])
        notify_search_finished(job)
    return job
