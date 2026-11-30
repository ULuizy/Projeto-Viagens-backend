from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from .models import Trip


class TripSerializer(serializers.ModelSerializer):
    interests = serializers.ListField(
        child=serializers.ChoiceField(choices=Trip.Interest.choices), required=False
    )
    nights = serializers.IntegerField(read_only=True)
    total_budget = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)
    budget_per_person = serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True)

    class Meta:
        model = Trip
        fields = (
            "id",
            "origin",
            "destination",
            "start_date",
            "end_date",
            "travelers",
            "budget",
            "budget_type",
            "currency",
            "transport_preference",
            "accommodation_type",
            "interests",
            "nights",
            "total_budget",
            "budget_per_person",
            "created_at",
            "updated_at",
        )
        read_only_fields = ("id", "currency", "created_at", "updated_at")

    def validate(self, attrs):
        # Reaproveita as regras de Trip.clean(), também usadas pelos formulários.
        candidate = Trip(interests=[])
        if self.instance:
            for field in ("origin", "destination", "start_date", "end_date", "interests"):
                setattr(candidate, field, getattr(self.instance, field))
        for field, value in attrs.items():
            setattr(candidate, field, value)
        try:
            candidate.clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict)
        return attrs
