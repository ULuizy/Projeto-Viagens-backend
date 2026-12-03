from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .models import User


def apply_plan_dates(user, changed):
    """Completa as datas quando o plano é alterado no admin, sem sobrescrever o que foi digitado junto."""
    new_plan = "plan" in changed
    if {"plan", "plan_started_at", "plan_expires_at"} & set(changed):
        user.plan_source = User.PlanSource.ADMIN
    if user.plan == User.Plan.FREE:
        user.plan_started_at = user.plan_expires_at = None
        return
    if user.plan_started_at is None or (new_plan and "plan_started_at" not in changed):
        user.plan_started_at = timezone.now()
    restarted = new_plan or "plan_started_at" in changed
    if "plan_expires_at" not in changed and (restarted or user.plan_expires_at is None):
        is_pass = user.plan == User.Plan.PASS
        user.plan_expires_at = user.plan_started_at + timedelta(days=settings.PASS_DAYS) if is_pass else None
