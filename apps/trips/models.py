from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Trip(models.Model):
    class BudgetType(models.TextChoices):
        TOTAL = "total", "Total para o grupo"
        PER_PERSON = "per_person", "Por pessoa"

    class TransportPreference(models.TextChoices):
        ANY = "any", "Sem preferência"
        PLANE = "plane", "Avião"
        BUS = "bus", "Ônibus"

    class AccommodationType(models.TextChoices):
        ANY = "any", "Sem preferência"
        HOTEL = "hotel", "Hotel"
        POUSADA = "pousada", "Pousada"
        HOSTEL = "hostel", "Hostel"
        APARTMENT = "apartment", "Apartamento / casa"

    class Interest(models.TextChoices):
        CULTURE = "culture", "Cultura e museus"
        NATURE = "nature", "Natureza e parques"
        BEACH = "beach", "Praia"
        GASTRONOMY = "gastronomy", "Gastronomia"
        NIGHTLIFE = "nightlife", "Vida noturna"
        SHOPPING = "shopping", "Compras"
        ADVENTURE = "adventure", "Aventura"
        HISTORY = "history", "História"

    MAX_DAYS = 60

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="trips")
    origin = models.CharField("origem", max_length=120)
    destination = models.CharField("destino", max_length=120)
    start_date = models.DateField("data de ida")
    end_date = models.DateField("data de volta")
    travelers = models.PositiveSmallIntegerField(
        "viajantes", default=1, validators=[MinValueValidator(1), MaxValueValidator(20)]
    )
    budget = models.DecimalField(
        "orçamento (R$)", max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    budget_type = models.CharField(
        "tipo de orçamento", max_length=20, choices=BudgetType.choices, default=BudgetType.TOTAL
    )
    currency = models.CharField("moeda", max_length=3, default="BRL", editable=False)
    transport_preference = models.CharField(
        "transporte preferido",
        max_length=10,
        choices=TransportPreference.choices,
        default=TransportPreference.ANY,
    )
    accommodation_type = models.CharField(
        "tipo de hospedagem",
        max_length=20,
        choices=AccommodationType.choices,
        default=AccommodationType.ANY,
    )
    interests = models.JSONField("interesses", default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-start_date", "-created_at"]
        verbose_name = "viagem"
        verbose_name_plural = "viagens"

    def __str__(self):
        return f"{self.origin} → {self.destination} ({self.start_date:%d/%m/%Y})"

    def clean(self):
        errors = {}
        if self.origin and self.destination and self.origin.strip().lower() == self.destination.strip().lower():
            errors["destination"] = "O destino deve ser diferente da origem."
        if self.start_date and self.end_date:
            if self.end_date < self.start_date:
                errors["end_date"] = "A data de volta não pode ser anterior à data de ida."
            elif (self.end_date - self.start_date).days + 1 > self.MAX_DAYS:
                errors["end_date"] = f"A viagem pode ter no máximo {self.MAX_DAYS} dias."
        if not isinstance(self.interests, list) or not set(self.interests) <= set(self.Interest.values):
            errors["interests"] = "Interesses inválidos."
        if errors:
            raise ValidationError(errors)

    @property
    def nights(self):
        return (self.end_date - self.start_date).days

    @property
    def days(self):
        return self.nights + 1

    @property
    def total_budget(self):
        """Orçamento total do grupo, independentemente de como foi informado."""
        if self.budget_type == self.BudgetType.PER_PERSON:
            return self.budget * self.travelers
        return self.budget

    @property
    def budget_per_person(self):
        return (self.total_budget / self.travelers).quantize(Decimal("0.01"))

    def interest_labels(self):
        labels = dict(self.Interest.choices)
        return [labels.get(i, i) for i in self.interests]
