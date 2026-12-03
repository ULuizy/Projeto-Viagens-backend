from datetime import datetime, timedelta
from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Itinerary(models.Model):
    trip = models.ForeignKey("trips.Trip", on_delete=models.CASCADE, related_name="itineraries")
    name = models.CharField("nome", max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    # Preenchido = qualquer pessoa com o link vê uma versão sem dados pessoais. Apagar revoga o link.
    share_token = models.CharField(max_length=43, unique=True, null=True, blank=True, editable=False)

    class Meta:
        ordering = ["-updated_at"]
        verbose_name = "roteiro"
        verbose_name_plural = "roteiros"

    def __str__(self):
        return self.name


class ItineraryDay(models.Model):
    itinerary = models.ForeignKey(Itinerary, on_delete=models.CASCADE, related_name="days")
    date = models.DateField("data")
    number = models.PositiveSmallIntegerField("dia")

    class Meta:
        ordering = ["date"]
        constraints = [models.UniqueConstraint(fields=["itinerary", "date"], name="unique_day_per_itinerary")]

    def __str__(self):
        return f"Dia {self.number} ({self.date:%d/%m})"


class ItineraryItem(models.Model):
    """
    Oferta selecionada para um dia do roteiro.

    A oferta é protegida contra exclusão isolada para preservar o histórico (fonte,
    preço consultado e data da consulta) mesmo após novas pesquisas.
    """

    day = models.ForeignKey(ItineraryDay, on_delete=models.CASCADE, related_name="items")
    offer = models.ForeignKey("search.Offer", on_delete=models.RESTRICT, related_name="itinerary_items")
    start_time = models.TimeField("início", null=True, blank=True)
    end_time = models.TimeField("fim", null=True, blank=True)
    quantity = models.PositiveIntegerField(
        "quantidade", default=1, validators=[MinValueValidator(1), MaxValueValidator(999)]
    )
    notes = models.CharField("observações", max_length=255, blank=True)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position", "id"]

    def __str__(self):
        return self.offer.title

    @property
    def category(self):
        return self.offer.category

    @property
    def cost(self):
        """Custo estimado do item (preço consultado x quantidade) ou None se desconhecido."""
        if self.offer.price is None:
            return None
        return (self.offer.price * self.quantity).quantize(Decimal("0.01"))

    @property
    def effective_end_time(self):
        """Fim informado ou estimado pela duração média de visita."""
        if self.end_time:
            return self.end_time
        if self.start_time and self.offer.visit_minutes:
            end = datetime.combine(self.day.date, self.start_time) + timedelta(minutes=self.offer.visit_minutes)
            return end.time() if end.date() == self.day.date else None
        return None
