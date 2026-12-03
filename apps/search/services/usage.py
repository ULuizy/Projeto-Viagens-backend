"""
Cota por plano para as ações que consomem APIs pagas (PLAN_LIMITS).

O contador fica no PostgreSQL (fonte de verdade): excluir viagens ou reiniciar o Redis não devolve consumo.
Gratuito e agência contam o mês corrente; o Passe conta desde o início dele. Equipe (staff) não tem limite.
"""

from contextlib import contextmanager
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone
from rest_framework.exceptions import APIException

from apps.accounts.models import User

from ..models import UsageCounter

LABELS = {"search": "Pesquisas", "deals": "Comparações de preço e páginas extras", "ai": "Pedidos à IA"}


class PlanLimit(APIException):
    status_code = 429
    default_code = "plan_limit"


def _period_start(user, plan):
    if plan == User.Plan.PASS and user.plan_started_at:
        return timezone.localdate(user.plan_started_at)
    return timezone.localdate().replace(day=1)


def _renews_on(plan):
    if plan == User.Plan.PASS:
        return None
    return (timezone.localdate().replace(day=1) + timedelta(days=32)).replace(day=1)


def _used(user, action, plan):
    counters = UsageCounter.objects.filter(user=user, action=action, plan=plan, day__gte=_period_start(user, plan))
    return counters.aggregate(total=Sum("count"))["total"] or 0


@transaction.atomic
def consume(user, action):
    """
    Desconta uma unidade e devolve o recibo (dia, plano) para um eventual estorno; PlanLimit (429) se a cota acabou.
    A linha do usuário é travada: pedidos simultâneos não passam do limite.
    """
    user = User.objects.select_for_update().get(pk=user.pk)
    plan = user.active_plan
    limit = settings.PLAN_LIMITS[plan].get(action)
    if user.is_staff or limit is None:
        return None
    if _used(user, action, plan) >= limit:
        renews = _renews_on(plan)
        when = f" A cota volta em {renews:%d/%m}." if renews else ""
        raise PlanLimit(f"Você já usou o limite do plano {plan.label}: {LABELS[action].lower()} ({limit}).{when}")
    day = timezone.localdate()
    counter, _ = UsageCounter.objects.get_or_create(user=user, action=action, day=day, plan=plan)
    UsageCounter.objects.filter(pk=counter.pk).update(count=F("count") + 1)
    return day, str(plan)


def refund(user, action, receipt):
    if receipt:
        day, plan = receipt
        UsageCounter.objects.filter(user=user, action=action, day=day, plan=plan, count__gt=0).update(count=F("count") - 1)


@contextmanager
def charge(user, action):
    """Desconta e devolve a unidade se a operação falhar (o usuário não paga por erro da fonte)."""
    receipt = consume(user, action)
    try:
        yield
    except Exception:
        refund(user, action, receipt)
        raise


def _limits(plan):
    limits = settings.PLAN_LIMITS[plan]
    return {"searches": limits.get("search"), "comparisons": limits.get("deals"), "ai": limits.get("ai")}


def public_plans():
    """Limites em vigor de cada plano, para a tela de planos nunca divergir da configuração. None = sem limite."""
    return {
        "free": _limits("free"), "pass_plan": _limits("pass"), "agency": _limits("agency"),
        "pass_days": settings.PASS_DAYS, "email_verification_required": settings.EMAIL_VERIFICATION_REQUIRED,
    }


def plan_status(user):
    """Plano do usuário e quanto já usou no período."""
    plan = user.active_plan
    return {
        "plan": str(plan), "label": plan.label, "unlimited": user.is_staff,
        "expires_at": user.plan_expires_at if plan != User.Plan.FREE else None,
        "renews_on": _renews_on(plan),
        "items": [
            {"action": action, "label": label, "used": _used(user, action, plan), "limit": settings.PLAN_LIMITS[plan].get(action)}
            for action, label in LABELS.items()
        ],
    }
