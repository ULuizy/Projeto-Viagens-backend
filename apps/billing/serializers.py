from rest_framework import serializers

from .models import Payment, Subscription

PAID_PLAN_CHOICES = [("pass", "Passe Viagem"), ("agency", "Agência")]
LANGUAGES = ["pt-BR", "en", "es"]  # idiomas do app; também são `locale` do Stripe


class PriceSerializer(serializers.Serializer):
    plan = serializers.ChoiceField(choices=PAID_PLAN_CHOICES)
    currency = serializers.CharField()
    amount = serializers.DecimalField(max_digits=10, decimal_places=2)


class BillingInfoSerializer(serializers.Serializer):
    enabled = serializers.BooleanField(help_text="Há pagamento configurado.")
    test_mode = serializers.BooleanField(help_text="Área restrita (sandbox): nenhum valor real é cobrado.")
    currencies = serializers.ListField(child=serializers.CharField())
    prices = PriceSerializer(many=True)


class SubscriptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Subscription
        fields = ("plan", "status", "currency", "current_period_end", "cancel_at_period_end")


class PaymentSerializer(serializers.ModelSerializer):
    amount = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)

    class Meta:
        model = Payment
        fields = ("id", "plan", "status", "currency", "amount", "created_at", "paid_at", "access_ends_at")


class BillingOverviewSerializer(BillingInfoSerializer):
    can_buy_pass = serializers.BooleanField()
    can_manage = serializers.BooleanField(help_text="Tem cadastro no Stripe: pode abrir o portal.")
    subscription = SubscriptionSerializer(allow_null=True)
    payments = PaymentSerializer(many=True)


class PortalSerializer(serializers.Serializer):
    language = serializers.ChoiceField(choices=LANGUAGES, default="pt-BR")


class CheckoutSerializer(PortalSerializer):
    plan = serializers.ChoiceField(choices=PAID_PLAN_CHOICES)
    currency = serializers.ChoiceField(choices=["brl", "usd", "eur"], default="brl")


class ConfirmSerializer(serializers.Serializer):
    session_id = serializers.CharField(max_length=255)


class RedirectSerializer(serializers.Serializer):
    url = serializers.URLField()
