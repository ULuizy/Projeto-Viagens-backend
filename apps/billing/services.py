"""
Cobrança dos planos pelo Stripe (Checkout hospedado, portal do cliente e webhooks).

- Passe Viagem: pagamento único que libera PASS_DAYS dias. Agência: assinatura mensal.
- O acesso só é liberado com o que o Stripe confirma (webhook ou consulta da sessão), nunca pelo retorno do navegador.
- `sync_user_plan` recalcula o plano a partir dos registros; é idempotente e não depende da ordem dos eventos.
- Plano dado à mão no admin (`plan_source=admin`) não é retirado por falta de pagamento no Stripe.
"""

import logging
from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, ValidationError

from apps.accounts.models import User
from apps.notifications.models import Notification
from apps.search.models import UsageCounter
from apps.search.services import usage

from . import stripe_api
from .models import BillingCustomer, Payment, StripeEvent, Subscription

logger = logging.getLogger(__name__)

PAID_PLANS = (User.Plan.PASS, User.Plan.AGENCY)
ACCESS_STATUSES = ("active", "trialing", "past_due")
ENDED_STATUSES = ("canceled", "incomplete_expired")
REUSE_CHECKOUT = timedelta(minutes=30)
# Nomes mostrados na página do Stripe, no idioma do app.
PRODUCT_NAMES = {
    "pt-BR": {"agency": "TripRoteiro — Agência (mensal)", "pass": "TripRoteiro — Passe Viagem ({days} dias)"},
    "en": {"agency": "TripRoteiro — Agency (monthly)", "pass": "TripRoteiro — Trip Pass ({days} days)"},
    "es": {"agency": "TripRoteiro — Agencia (mensual)", "pass": "TripRoteiro — Pase de Viaje ({days} días)"},
}


class BillingConflict(APIException):
    status_code = 409
    default_code = "billing_conflict"


def prices():
    """[{plan, currency, amount}] à venda, conforme a configuração."""
    return [
        {"plan": str(plan), "currency": currency, "amount": (Decimal(cents) / 100).quantize(Decimal("0.01"))}
        for plan in PAID_PLANS
        for currency in settings.BILLING_CURRENCIES
        if (cents := settings.PLAN_PRICES[plan].get(currency))
    ]


def public_info():
    on = stripe_api.enabled()
    return {"enabled": on, "test_mode": on and not stripe_api.live_key(), "currencies": settings.BILLING_CURRENCIES, "prices": prices()}


def _mode():
    return stripe_api.live_key()


def _active_subscription(user):
    return user.subscriptions.filter(livemode=_mode(), status__in=ACCESS_STATUSES).first()


def _running_pass(user):
    return user.payments.filter(
        livemode=_mode(), plan=User.Plan.PASS, status=Payment.Status.PAID, access_ends_at__gt=timezone.now()
    ).exists()


def _pass_exhausted(user):
    items = usage.plan_status(user)["items"]
    return any(i["limit"] is not None and i["used"] >= i["limit"] for i in items)


def can_buy_pass(user):
    """Passe novo começa uma cota nova; enquanto o atual tem saldo, comprar outro só desperdiçaria o que foi pago."""
    return not _active_subscription(user) and (not _running_pass(user) or user.active_plan != User.Plan.PASS or _pass_exhausted(user))


def _customer(user):
    customer = BillingCustomer.objects.filter(user=user).first()
    if customer and customer.livemode == _mode():
        return customer
    data = stripe_api.request("customers", "POST", "/v1/customers", {"email": user.email or None, "metadata": {"user_id": user.pk}})
    customer, _ = BillingCustomer.objects.update_or_create(user=user, defaults={"stripe_id": data["id"], "livemode": _mode()})
    return customer


def _expire_pending(user):
    """Fecha páginas de pagamento antigas, para não haver duas compras em paralelo. Melhor esforço."""
    for payment in user.payments.filter(status=Payment.Status.PENDING, stripe_session_id__isnull=False, livemode=_mode()):
        try:
            stripe_api.request("expire", "POST", f"/v1/checkout/sessions/{stripe_api.path_id(payment.stripe_session_id)}/expire")
        except stripe_api.BillingFailed:
            continue  # já concluída (boleto aguardando) ou já expirada: o webhook resolve
        payment.status = Payment.Status.EXPIRED
        payment.save(update_fields=["status"])


@transaction.atomic
def create_checkout(user, plan, currency, language="pt-BR"):
    """Devolve o endereço da página de pagamento do Stripe."""
    if not stripe_api.enabled():
        raise stripe_api.BillingUnavailable
    cents = settings.PLAN_PRICES.get(plan, {}).get(currency)
    if plan not in PAID_PLANS or currency not in settings.BILLING_CURRENCIES or not cents:
        raise ValidationError({"currency": ["Este plano não está à venda nesta moeda."]})
    user = User.objects.select_for_update().get(pk=user.pk)  # toque duplo entra em fila
    if _active_subscription(user):
        raise BillingConflict("Você já tem uma assinatura. Use “Gerenciar pagamento”.", code="subscription_active")
    if plan == User.Plan.PASS and not can_buy_pass(user):
        raise BillingConflict("Seu Passe ainda tem saldo. Compre outro quando um limite acabar ou o prazo terminar.", code="pass_active")
    recent = user.payments.filter(
        plan=plan, currency=currency, amount_cents=cents, status=Payment.Status.PENDING, livemode=_mode(),
        created_at__gte=timezone.now() - REUSE_CHECKOUT,
    ).exclude(checkout_url="").first()
    if recent:
        return recent.checkout_url
    _expire_pending(user)
    customer = _customer(user)
    payment = Payment.objects.create(user=user, plan=plan, currency=currency, amount_cents=cents, livemode=_mode())
    price = {"currency": currency, "unit_amount": cents}
    price["product_data"] = {"name": PRODUCT_NAMES[language][str(plan)].format(days=settings.PASS_DAYS)}
    if plan == User.Plan.AGENCY:
        price["recurring"] = {"interval": "month"}
    # Sem `payment_method_types`: o Stripe oferece os meios ativados no painel que servem para a moeda (cartão, Pix...).
    session = stripe_api.request(
        "checkout", "POST", "/v1/checkout/sessions",
        {
            "mode": "subscription" if plan == User.Plan.AGENCY else "payment",
            "customer": customer.stripe_id,
            "client_reference_id": user.pk,
            "metadata": {"payment_id": payment.pk, "plan": str(plan)},
            "line_items": [{"price_data": price, "quantity": 1}],
            "locale": language,
            "success_url": f"{settings.FRONTEND_URL}/pagamento/sucesso?session_id={{CHECKOUT_SESSION_ID}}",
            "cancel_url": f"{settings.FRONTEND_URL}/planos?pagamento=cancelado",
        },
        idempotency_key=f"checkout-{customer.stripe_id}-{payment.pk}-{int(payment.created_at.timestamp())}",
    )
    payment.stripe_session_id = session["id"]
    payment.checkout_url = session["url"]
    payment.save(update_fields=["stripe_session_id", "checkout_url"])
    return payment.checkout_url


def create_portal(user, language="pt-BR"):
    """Portal do Stripe: trocar cartão, ver recibos e cancelar a assinatura."""
    customer = BillingCustomer.objects.filter(user=user, livemode=_mode()).first()
    if customer is None:
        raise BillingConflict("Você ainda não fez nenhum pagamento.", code="no_customer")
    data = stripe_api.request(
        "portal", "POST", "/v1/billing_portal/sessions",
        {"customer": customer.stripe_id, "return_url": f"{settings.FRONTEND_URL}/planos", "locale": language},
    )
    return data["url"]


@transaction.atomic
def sync_user_plan(user_id):
    user = User.objects.select_for_update().filter(pk=user_id).first()
    if user is None:
        return
    now = timezone.now()
    grace = timedelta(days=settings.BILLING_GRACE_DAYS)
    access = []
    for sub in user.subscriptions.filter(livemode=_mode(), status__in=ACCESS_STATUSES):
        # Cobrança em atraso: o período novo ainda não foi pago, então só a tolerância a partir do início dele.
        base = (sub.current_period_start if sub.status == "past_due" else sub.current_period_end) or now
        if base + grace > now:
            access.append((base + grace, sub.current_period_start or now))
    passes = list(user.payments.filter(
        livemode=_mode(), plan=User.Plan.PASS, status=Payment.Status.PAID, access_ends_at__gt=now
    ).order_by("-access_starts_at"))
    if access:
        expires, started = max(access)
        keep = user.plan == User.Plan.AGENCY and user.plan_source == User.PlanSource.STRIPE and user.plan_started_at
        values = (User.Plan.AGENCY, user.plan_started_at if keep else started, expires, User.PlanSource.STRIPE)
    elif passes:
        values = (User.Plan.PASS, passes[0].access_starts_at, max(p.access_ends_at for p in passes), User.PlanSource.STRIPE)
    elif user.plan_source == User.PlanSource.STRIPE:
        values = (User.Plan.FREE, None, None, User.PlanSource.ADMIN)
    else:
        return
    user.plan, user.plan_started_at, user.plan_expires_at, user.plan_source = values
    user.save(update_fields=["plan", "plan_started_at", "plan_expires_at", "plan_source"])


def _notify(user, title, body):
    Notification.objects.create(user=user, kind=Notification.Kind.BILLING, title=title, body=body, link="/planos")


def _paid_pass(payment):
    now = timezone.now()
    payment.access_starts_at = now
    payment.access_ends_at = now + timedelta(days=settings.PASS_DAYS)
    # Cota nova: o que foi usado hoje em um passe anterior não conta neste.
    UsageCounter.objects.filter(user=payment.user, plan=User.Plan.PASS, day=timezone.localdate()).delete()


@transaction.atomic
def fulfill_session(session):
    """Libera o que foi comprado em uma sessão de Checkout já consultada no Stripe. Pode ser chamada várias vezes."""
    payment = Payment.objects.select_for_update().filter(stripe_session_id=session["id"]).first()
    if payment is None or payment.status not in (Payment.Status.PENDING, Payment.Status.EXPIRED, Payment.Status.FAILED):
        return
    if session.get("payment_status") == "unpaid":
        return  # boleto ou outro meio demorado: aguarda async_payment_succeeded
    subscription_id = session.get("subscription")
    if not subscription_id and (session.get("amount_total"), session.get("currency")) != (payment.amount_cents, payment.currency):
        logger.error("Sessão %s com valor diferente do pedido; plano não liberado", payment.pk)
        return
    payment.status = Payment.Status.PAID
    payment.paid_at = timezone.now()
    payment.stripe_payment_intent = session.get("payment_intent") or ""
    payment.checkout_url = ""
    if payment.user is None:
        logger.error("Pagamento %s confirmado para uma conta excluída: reembolse no painel do Stripe", payment.pk)
    elif payment.plan == User.Plan.PASS:
        _paid_pass(payment)
    payment.save()
    if payment.user:
        if subscription_id:
            refresh_subscription(subscription_id)
        sync_user_plan(payment.user_id)
        _notify(payment.user, "Pagamento confirmado", "Seu plano já está liberado.")


def _retrieve_session(session_id):
    return stripe_api.get("session", f"/v1/checkout/sessions/{stripe_api.path_id(session_id)}")


def confirm_session(user, session_id):
    """Volta da página de pagamento: consulta o Stripe sem depender do webhook ter chegado."""
    payment = user.payments.filter(stripe_session_id=session_id).first()
    if payment is None:
        raise NotFound("Pagamento não encontrado.")
    if payment.status == Payment.Status.PENDING:
        session = _retrieve_session(session_id)
        if session.get("status") == "complete":
            fulfill_session(session)
        elif session.get("status") == "expired":
            _close_session(session_id, Payment.Status.EXPIRED)
        payment.refresh_from_db()
    return payment


def _close_session(session_id, status):
    Payment.objects.filter(stripe_session_id=session_id, status=Payment.Status.PENDING).update(status=status, checkout_url="")


def _timestamp(value):
    return datetime.fromtimestamp(value, tz=dt_timezone.utc) if value else None


@transaction.atomic
def refresh_subscription(subscription_id):
    """Copia o estado atual da assinatura (consultado, pois eventos podem chegar fora de ordem)."""
    data = stripe_api.get("subscription", f"/v1/subscriptions/{stripe_api.path_id(subscription_id)}")
    customer = BillingCustomer.objects.select_related("user").filter(stripe_id=data.get("customer")).first()
    if customer is None:
        logger.warning("Assinatura de um cliente desconhecido (conta excluída?)")
        return None
    item = data["items"]["data"][0]
    price = item.get("price") or {}
    sub, _ = Subscription.objects.update_or_create(
        stripe_id=data["id"],
        defaults={
            "user": customer.user, "plan": User.Plan.AGENCY, "status": data["status"],
            "currency": price.get("currency") or "", "amount_cents": price.get("unit_amount") or 0,
            "current_period_start": _timestamp(item.get("current_period_start")),
            "current_period_end": _timestamp(item.get("current_period_end")),
            "cancel_at_period_end": bool(data.get("cancel_at_period_end") or data.get("cancel_at")),
            "livemode": bool(data.get("livemode")),
        },
    )
    sync_user_plan(customer.user_id)
    return sub


def _invoice_subscription(invoice):
    parent = invoice.get("parent") or {}
    if parent.get("type") != "subscription_details":
        return None
    return (parent.get("subscription_details") or {}).get("subscription")


def _invoice_event(invoice, paid):
    subscription_id = _invoice_subscription(invoice)
    sub = refresh_subscription(subscription_id) if subscription_id else None
    if sub is None:
        return
    if not paid:
        _notify(sub.user, "Não conseguimos cobrar sua assinatura", "Atualize o pagamento em Planos para não perder o acesso.")
    elif invoice.get("billing_reason") != "subscription_create" and invoice.get("amount_paid"):
        # A primeira cobrança já está registrada pela sessão de Checkout; aqui entram as renovações.
        Payment.objects.get_or_create(
            stripe_invoice_id=invoice["id"],
            defaults={
                "user": sub.user, "plan": sub.plan, "status": Payment.Status.PAID, "currency": invoice["currency"],
                "amount_cents": invoice["amount_paid"], "paid_at": timezone.now(), "livemode": sub.livemode,
            },
        )


def _set_by_intent(intent, status, only=None):
    if not intent:
        return
    payments = Payment.objects.filter(stripe_payment_intent=intent)
    if only:
        payments = payments.filter(status=only)
    for payment in payments:
        payment.status = status
        payment.save(update_fields=["status"])
        if payment.user_id:
            sync_user_plan(payment.user_id)


def _dispatch(kind, data):
    if kind in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
        fulfill_session(_retrieve_session(data["id"]))
    elif kind == "checkout.session.async_payment_failed":
        _close_session(data["id"], Payment.Status.FAILED)
    elif kind == "checkout.session.expired":
        _close_session(data["id"], Payment.Status.EXPIRED)
    elif kind.startswith("customer.subscription."):
        refresh_subscription(data["id"])
    elif kind in ("invoice.paid", "invoice.payment_failed"):
        _invoice_event(data, paid=kind == "invoice.paid")
    elif kind == "charge.refunded" and data.get("refunded"):  # reembolso total; parcial não retira o acesso
        _set_by_intent(data.get("payment_intent"), Payment.Status.REFUNDED)
    elif kind == "charge.dispute.created":
        _set_by_intent(data.get("payment_intent"), Payment.Status.DISPUTED)
    elif kind == "charge.dispute.closed" and data.get("status") == "won":
        _set_by_intent(data.get("payment_intent"), Payment.Status.PAID, only=Payment.Status.DISPUTED)


@transaction.atomic
def handle_event(event):
    """Processa cada evento uma vez. Se falhar, nada é gravado e o Stripe reenvia."""
    if bool(event.get("livemode")) != _mode():
        logger.warning("Evento do Stripe de outro modo (teste/produção) ignorado")
        return
    _, new = StripeEvent.objects.get_or_create(
        event_id=event["id"], defaults={"type": event["type"], "livemode": bool(event.get("livemode"))}
    )
    if new:
        _dispatch(event["type"], event["data"]["object"])


def cancel_everything(user):
    """Antes de excluir a conta: encerra assinaturas para ninguém continuar sendo cobrado. Falha impede a exclusão."""
    for sub in user.subscriptions.exclude(status__in=ENDED_STATUSES).filter(livemode=_mode()):
        try:
            stripe_api.request("cancel", "DELETE", f"/v1/subscriptions/{stripe_api.path_id(sub.stripe_id)}")
        except stripe_api.BillingFailed as exc:
            if getattr(exc, "stripe_code", None) != "resource_missing":
                raise
        sub.status = "canceled"
        sub.save(update_fields=["status"])
    if stripe_api.enabled():
        _expire_pending(user)


def overview(user):
    sub = _active_subscription(user)
    return {
        **public_info(),
        "can_buy_pass": can_buy_pass(user),
        "can_manage": BillingCustomer.objects.filter(user=user, livemode=_mode()).exists(),
        "subscription": sub,
        "payments": user.payments.filter(livemode=_mode()).exclude(status=Payment.Status.EXPIRED)[:10],
    }
