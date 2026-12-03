"""
Registros de cobrança. A fonte de verdade do pagamento é o Stripe; aqui fica o necessário para liberar o plano, mostrar o
histórico e auditar. Nenhum dado de cartão passa pelo TripRoteiro (o pagamento é feito na página do Stripe).
"""

from decimal import Decimal

from django.conf import settings
from django.db import models


class BillingCustomer(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="billing_customer")
    stripe_id = models.CharField(max_length=80, unique=True)
    livemode = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "cliente no Stripe"
        verbose_name_plural = "clientes no Stripe"

    def __str__(self):
        return self.stripe_id


class Payment(models.Model):
    """Uma compra (Passe) ou uma cobrança de assinatura. Mantida mesmo se a conta for excluída (obrigação fiscal)."""

    class Status(models.TextChoices):
        PENDING = "pending", "Aguardando pagamento"
        PAID = "paid", "Pago"
        FAILED = "failed", "Falhou"
        EXPIRED = "expired", "Expirado"
        REFUNDED = "refunded", "Reembolsado"
        DISPUTED = "disputed", "Contestado"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="payments")
    plan = models.CharField("plano", max_length=10)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    currency = models.CharField("moeda", max_length=3)
    amount_cents = models.PositiveIntegerField("valor em centavos")
    stripe_session_id = models.CharField(max_length=255, unique=True, null=True, blank=True)
    stripe_invoice_id = models.CharField(max_length=255, unique=True, null=True, blank=True)
    stripe_payment_intent = models.CharField(max_length=255, blank=True, db_index=True)
    checkout_url = models.TextField(blank=True)
    livemode = models.BooleanField("produção", default=False)
    paid_at = models.DateTimeField("pago em", null=True, blank=True)
    access_starts_at = models.DateTimeField("acesso desde", null=True, blank=True)
    access_ends_at = models.DateTimeField("acesso até", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "pagamento"
        verbose_name_plural = "pagamentos"

    def __str__(self):
        return f"{self.plan} {self.amount} {self.currency.upper()} ({self.get_status_display()})"

    @property
    def amount(self):
        return (Decimal(self.amount_cents) / 100).quantize(Decimal("0.01"))


class Subscription(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="subscriptions")
    stripe_id = models.CharField(max_length=255, unique=True)
    plan = models.CharField("plano", max_length=10)
    status = models.CharField("situação no Stripe", max_length=30)
    currency = models.CharField("moeda", max_length=3, blank=True)
    amount_cents = models.PositiveIntegerField("valor em centavos", default=0)
    current_period_start = models.DateTimeField(null=True, blank=True)
    current_period_end = models.DateTimeField("fim do período", null=True, blank=True)
    cancel_at_period_end = models.BooleanField("cancela no fim do período", default=False)
    livemode = models.BooleanField("produção", default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        verbose_name = "assinatura"
        verbose_name_plural = "assinaturas"

    def __str__(self):
        return f"{self.plan} {self.status}"


class StripeEvent(models.Model):
    """Eventos já processados: o Stripe reenvia e não garante ordem."""

    event_id = models.CharField(max_length=255, unique=True)
    type = models.CharField("tipo", max_length=100)
    livemode = models.BooleanField("produção", default=False)
    processed_at = models.DateTimeField("processado em", auto_now_add=True)

    class Meta:
        ordering = ["-processed_at"]
        verbose_name = "evento do Stripe"
        verbose_name_plural = "eventos do Stripe"

    def __str__(self):
        return f"{self.type} {self.event_id}"
