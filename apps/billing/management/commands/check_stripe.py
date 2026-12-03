from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.billing import stripe_api


class Command(BaseCommand):
    help = "Confere a configuração do Stripe com uma consulta de saldo (não cobra nada)."

    def handle(self, *args, **options):
        if not stripe_api.enabled():
            raise CommandError("Defina STRIPE_SECRET_KEY (chave de produção exige STRIPE_ALLOW_LIVE=True).")
        try:
            stripe_api.get("ping", "/v1/balance")
        except Exception as exc:  # noqa: BLE001 - mostrar o motivo ao operador, sem a chave
            raise CommandError(f"O Stripe recusou a consulta: {exc}") from None
        mode = "PRODUÇÃO" if stripe_api.live_key() else "área restrita (teste)"
        self.stdout.write(self.style.SUCCESS(f"Chave aceita: {mode}."))
        if not settings.STRIPE_WEBHOOK_SECRETS:
            self.stdout.write(self.style.WARNING("Falta STRIPE_WEBHOOK_SECRET: o webhook responderá 503."))
        self.stdout.write(f"Retorno do pagamento: {settings.FRONTEND_URL}/pagamento/sucesso")
