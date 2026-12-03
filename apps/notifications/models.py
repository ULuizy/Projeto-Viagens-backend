from django.conf import settings
from django.db import models


class Notification(models.Model):
    """Aviso dentro do app (sino). Ex.: pesquisa concluída."""

    class Kind(models.TextChoices):
        SEARCH_COMPLETED = "search_completed", "Pesquisa concluída"
        SEARCH_PARTIAL = "search_partial", "Pesquisa concluída com falhas"
        SEARCH_FAILED = "search_failed", "Pesquisa falhou"
        BOOKING_CONFIRMED = "booking_confirmed", "Passagem confirmada"
        BOOKING_ATTENTION = "booking_attention", "Passagem requer atenção"
        BILLING = "billing", "Pagamento"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=30, choices=Kind.choices)
    title = models.CharField(max_length=120)
    body = models.CharField(max_length=255, blank=True)
    link = models.CharField("rota no app", max_length=200, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"])]
        verbose_name = "notificação"
        verbose_name_plural = "notificações"

    def __str__(self):
        return self.title
