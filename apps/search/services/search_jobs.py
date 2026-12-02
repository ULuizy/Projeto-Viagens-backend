"""Criação e execução das pesquisas assíncronas (SearchJob)."""

import logging
import time
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.notifications.services import notify_search_finished

from ..models import Offer, SearchJob
from ..providers.base import ProviderError, SearchQuery, TemporaryProviderError
from ..providers.registry import get_providers
from . import cache, usage
from .offers import build_offer, replace_provider_offers

logger = logging.getLogger(__name__)


def start_search(trip, categories=None):
    """Cria a pesquisa e agenda a execução no Celery após o commit da transação."""
    from ..tasks import run_search_job  # import tardio evita ciclo tasks -> services

    job = SearchJob.objects.create(trip=trip, categories=sorted(set(categories or Offer.Category.values)))
    transaction.on_commit(lambda: run_search_job.delay(job.pk))
    return job


def running_search(trip, categories=None):
    """Pesquisa ainda em andamento que já cobre o pedido (mesmos dados da viagem), ou None."""
    since = max(trip.updated_at, timezone.now() - timedelta(seconds=settings.CELERY_TASK_TIME_LIMIT))
    wanted = set(categories or Offer.Category.values)
    unfinished = trip.search_jobs.exclude(status__in=SearchJob.FINISHED).filter(created_at__gte=since)
    return next((job for job in unfinished.order_by("-created_at") if wanted <= set(job.categories)), None)


@transaction.atomic
def request_search(trip, user, categories=None):
    """
    Pedido de pesquisa vindo do usuário: reaproveita a que está em andamento (toque duplo, outra aba) em vez de
    consultar as fontes de novo; senão, desconta da cota diária e cria uma.
    """
    trip = type(trip).objects.select_for_update().get(pk=trip.pk)  # dois pedidos simultâneos entram em fila
    job = running_search(trip, categories)
    if job is None:
        usage.consume(user, "search")
        job = start_search(trip, categories)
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


def fetch_items(provider, query, categories):
    """
    Consulta um provedor (com cache, retry e cota) e devolve (retrieved_at, items, from_cache).

    Não grava nada no banco: é o ponto de entrada para outros consumidores dos serviços de
    pesquisa, como o assistente de IA futuro, que não passam por viagens nem por SearchJob.
    """
    key = cache.cache_key(provider, query, categories)
    cached = cache.get_cached(key)
    if cached:
        return cached[0], cached[1], True
    items = _call_with_retries(provider, query, categories)
    retrieved_at = timezone.now()
    cache.set_cached(key, retrieved_at, items, ttl=provider.cache_ttl)
    return retrieved_at, items, False


def _run_provider(job, provider, query, categories):
    try:
        retrieved_at, items, cached = fetch_items(provider, query, categories)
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

    replace_provider_offers(job.trip, job, provider, categories, offers)
    next_page = getattr(items, "next_page_token", "")
    _record(job, provider, categories, "ok", count=len(offers), cached=cached, next_page=next_page)


def _call_with_retries(provider, query, categories):
    """Repete falhas transitórias com backoff exponencial e número limitado de tentativas."""
    attempts = max(provider.max_attempts or settings.SEARCH_PROVIDER_MAX_ATTEMPTS, 1)
    for attempt in range(1, attempts + 1):
        try:
            return provider.search(query, categories, timeout=settings.SEARCH_PROVIDER_TIMEOUT)
        except (TemporaryProviderError, TimeoutError, ConnectionError) as exc:
            if attempt == attempts:
                raise TemporaryProviderError("Fonte indisponível ou sem resposta.") from exc
            time.sleep(settings.SEARCH_PROVIDER_BACKOFF_SECONDS * 2 ** (attempt - 1))
    return []


def _record(job, provider, categories, status, count=0, cached=False, message="", next_page=""):
    job.provider_results.append(
        {
            "provider": provider.name,
            "label": provider.label,
            "categories": sorted(categories),
            "status": status,
            "count": count,
            "cached": cached,
            "message": message,
            # Paginação (só no servidor; a API expõe apenas `has_more_accommodations`).
            "next_page": next_page,
            "pages": 1,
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
