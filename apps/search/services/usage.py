"""
Cota diária por usuário gratuito para as ações que consomem APIs pagas (FREE_DAILY_LIMITS).

O contador fica no PostgreSQL (fonte de verdade): excluir viagens ou reiniciar o Redis não devolve consumo.
Equipe (staff) não tem limite. Ação sem limite configurado é livre.
"""

from contextlib import contextmanager

from django.conf import settings
from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import APIException

from ..models import UsageCounter

LABELS = {"search": "pesquisas", "deals": "comparações de preços", "more": "páginas extras de hospedagens"}


class PlanLimit(APIException):
    status_code = 429
    default_code = "plan_limit"


def _limit(user, action):
    return None if user.is_staff else settings.FREE_DAILY_LIMITS.get(action)


def consume(user, action):
    """Desconta uma unidade; PlanLimit (429) se a cota do dia acabou. A contagem é atômica."""
    limit = _limit(user, action)
    if limit is None:
        return
    counter, _ = UsageCounter.objects.get_or_create(user=user, action=action, day=timezone.localdate())
    if not UsageCounter.objects.filter(pk=counter.pk, count__lt=limit).update(count=F("count") + 1):
        raise PlanLimit(f"Você usou as {limit} {LABELS[action]} de hoje no plano gratuito. A cota volta amanhã.")


def refund(user, action):
    if _limit(user, action) is not None:
        UsageCounter.objects.filter(user=user, action=action, day=timezone.localdate(), count__gt=0).update(count=F("count") - 1)


@contextmanager
def charge(user, action):
    """Desconta e devolve a unidade se a operação falhar (o usuário não paga por erro da fonte)."""
    consume(user, action)
    try:
        yield
    except Exception:
        refund(user, action)
        raise
