from celery import shared_task
from celery.exceptions import SoftTimeLimitExceeded
from django.db import OperationalError

from .services.search_jobs import execute_search_job, fail_job


@shared_task(
    autoretry_for=(OperationalError,),
    retry_backoff=True,
    retry_backoff_max=60,
    max_retries=3,
)
def run_search_job(job_id):
    """Executa a pesquisa. Idempotente: pesquisas finalizadas não são reprocessadas."""
    try:
        job = execute_search_job(job_id)
    except SoftTimeLimitExceeded:
        fail_job(job_id, "Tempo limite da pesquisa excedido; exibindo resultados parciais.")
        return None
    return job.status if job else None
