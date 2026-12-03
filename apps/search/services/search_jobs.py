"""Criação e execução das pesquisas assíncronas (SearchJob)."""

import logging
import time
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, PermissionDenied

from apps.notifications.services import notify_search_finished

from ..models import Offer, SearchJob
from ..providers.base import ProviderError, SearchQuery, TemporaryProviderError
from ..providers.registry import get_providers
from . import cache, usage
from .offers import build_offer, replace_provider_offers

logger = logging.getLogger(__name__)


class SearchConflict(APIException):
    status_code = 409
    default_code = "search_conflict"


def _schedule(job):
    from ..tasks import run_search_job  # import tardio evita ciclo tasks -> services

    transaction.on_commit(lambda: run_search_job.delay(job.pk))


def start_search(trip, categories=None, pending=(), receipt=None):
    """Cria a pesquisa e agenda a execução no Celery após o commit da transação."""
    day, plan = receipt or (None, "")
    job = SearchJob.objects.create(
        trip=trip, categories=sorted(set(categories or Offer.Category.values)),
        pending_categories=sorted(pending), quota_day=day, quota_plan=plan,
    )
    _schedule(job)
    return job


@transaction.atomic
def fetch_pending(job, categories):
    """Pesquisa categorias deixadas para depois. Faz parte da mesma pesquisa: não consome cota. Idempotente."""
    job = SearchJob.objects.select_for_update().select_related("trip").get(pk=job.pk)
    wanted = set(categories) & set(job.pending_categories)
    if not wanted:
        return job
    if not job.is_finished:
        raise SearchConflict("Aguarde a pesquisa terminar.")
    if job.trip.updated_at > job.created_at:  # senão, editar a viagem daria pesquisa de outro destino sem cota
        raise SearchConflict("A viagem mudou desde esta pesquisa. Faça uma nova pesquisa.", code="trip_changed")
    job.categories = sorted(wanted | set(job.categories))
    job.pending_categories = sorted(set(job.pending_categories) - wanted)
    job.status = SearchJob.Status.PENDING
    job.message = ""
    job.save(update_fields=["categories", "pending_categories", "status", "message"])
    _schedule(job)
    return job


def running_search(trip, categories=None):
    """Pesquisa ainda em andamento que já cobre o pedido (mesmos dados da viagem), ou None."""
    since = max(trip.updated_at, timezone.now() - timedelta(seconds=settings.CELERY_TASK_TIME_LIMIT))
    wanted = set(categories or Offer.Category.values)
    unfinished = trip.search_jobs.exclude(status__in=SearchJob.FINISHED).filter(created_at__gte=since)
    jobs = unfinished.order_by("-created_at")
    return next((job for job in jobs if wanted <= set(job.categories) | set(job.pending_categories)), None)


@transaction.atomic
def request_search(trip, user, categories=None):
    """
    Pedido de pesquisa vindo do usuário: reaproveita a que está em andamento (toque duplo, outra aba) em vez de
    consultar as fontes de novo; senão, desconta da cota do plano e cria uma.
    """
    if settings.EMAIL_VERIFICATION_REQUIRED and not (user.is_staff or user.email_verified_at):
        raise PermissionDenied("Confirme seu e-mail para pesquisar. Reenvie o link em Perfil.", code="email_not_verified")
    trip = type(trip).objects.select_for_update().get(pk=trip.pk)  # dois pedidos simultâneos entram em fila
    job = running_search(trip, categories)
    if job is None:
        receipt = usage.consume(user, "search")
        wanted = set(categories or Offer.Category.values)
        later = wanted & set(settings.SEARCH_ON_DEMAND_CATEGORIES)
        if later == wanted:  # pediu só categorias sob demanda: pesquisa agora
            later = set()
        job = start_search(trip, wanted - later, later, receipt)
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
    job.save(update_fields=["status", "started_at"])

    query = SearchQuery.from_trip(job.trip)
    categories = set(job.categories)
    for provider in get_providers():
        done = {c for r in job.provider_results if r["provider"] == provider.name for c in r["categories"]}
        provider_categories = categories.intersection(provider.categories) - done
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
    _close(job, message)


def _close(job, message):
    first_run = job.finished_at is None
    job.message = message[:255]
    job.finished_at = timezone.now()
    job.save(update_fields=["status", "message", "finished_at"])
    if first_run:
        if job.status == SearchJob.Status.FAILED:
            _refund(job)
        notify_search_finished(job)


def _refund(job):
    if job.quota_day:
        usage.refund(job.trip.user, "search", (job.quota_day, job.quota_plan))
        job.quota_day = None
        job.save(update_fields=["quota_day"])


def fail_job(job_id, message):
    """Encerra uma pesquisa interrompida (ex.: tempo limite da tarefa), mantendo o que já foi salvo."""
    job = SearchJob.objects.filter(pk=job_id).first()
    if job and not job.is_finished:
        job.status = SearchJob.Status.PARTIAL if job.offers_count else SearchJob.Status.FAILED
        _close(job, message)
    return job
