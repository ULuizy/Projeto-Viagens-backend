from rest_framework import serializers

from apps.search.models import Offer
from apps.search.serializers import OfferSerializer

from .models import Itinerary, ItineraryDay, ItineraryItem
from .services.sharing import share_url


class ItineraryItemSerializer(serializers.ModelSerializer):
    """Item do roteiro. A oferta guarda fonte, preço e data da consulta (histórico)."""

    offer = OfferSerializer(read_only=True)
    cost = serializers.DecimalField(
        max_digits=14,
        decimal_places=2,
        read_only=True,
        allow_null=True,
        help_text="Preço consultado x quantidade; nulo quando o preço é desconhecido.",
    )
    effective_end_time = serializers.TimeField(read_only=True, allow_null=True)

    class Meta:
        model = ItineraryItem
        fields = (
            "id",
            "day",
            "offer",
            "start_time",
            "end_time",
            "effective_end_time",
            "quantity",
            "notes",
            "position",
            "cost",
        )
        read_only_fields = ("id", "position", "cost")

    def validate_day(self, day):
        if self.instance and day.itinerary_id != self.instance.day.itinerary_id:
            raise serializers.ValidationError("O dia não pertence a este roteiro.")
        return day


class ItineraryItemCreateSerializer(serializers.Serializer):
    day = serializers.PrimaryKeyRelatedField(queryset=ItineraryDay.objects.all())
    offer = serializers.PrimaryKeyRelatedField(queryset=Offer.objects.all())
    start_time = serializers.TimeField(required=False, allow_null=True)
    end_time = serializers.TimeField(required=False, allow_null=True)
    quantity = serializers.IntegerField(required=False, min_value=1, max_value=999)
    notes = serializers.CharField(required=False, allow_blank=True, max_length=255)

    def validate(self, attrs):
        itinerary = self.context["itinerary"]
        if attrs["day"].itinerary_id != itinerary.pk:
            raise serializers.ValidationError({"day": "O dia não pertence a este roteiro."})
        if attrs["offer"].trip_id != itinerary.trip_id:
            raise serializers.ValidationError({"offer": "A oferta não pertence a esta viagem."})
        return attrs


class ItemMoveSerializer(serializers.Serializer):
    direction = serializers.ChoiceField(choices=["up", "down"])


class ItineraryDaySerializer(serializers.ModelSerializer):
    items = ItineraryItemSerializer(many=True, read_only=True)

    class Meta:
        model = ItineraryDay
        fields = ("id", "number", "date", "items")


class ItineraryDayRefSerializer(serializers.ModelSerializer):
    class Meta:
        model = ItineraryDay
        fields = ("id", "number", "date")


class ItinerarySerializer(serializers.ModelSerializer):
    days = ItineraryDayRefSerializer(many=True, read_only=True)
    share_url = serializers.SerializerMethodField(help_text="Link público do roteiro, ou null se não compartilhado.")

    def get_share_url(self, obj) -> str | None:
        return share_url(obj)

    class Meta:
        model = Itinerary
        fields = ("id", "trip", "name", "days", "share_url", "created_at", "updated_at")
        read_only_fields = ("id", "trip", "created_at", "updated_at")


class ItineraryCreateSerializer(serializers.Serializer):
    name = serializers.CharField(required=False, allow_blank=True, max_length=120)
    generate = serializers.BooleanField(
        default=True,
        help_text="true: monta o roteiro por regras a partir das ofertas; false: roteiro vazio.",
    )


class CostSummarySerializer(serializers.Serializer):
    currency = serializers.CharField()
    by_category = serializers.DictField(child=serializers.DecimalField(max_digits=14, decimal_places=2))
    total = serializers.DecimalField(max_digits=14, decimal_places=2)
    per_person = serializers.DecimalField(max_digits=14, decimal_places=2)
    budget = serializers.DecimalField(max_digits=14, decimal_places=2)
    balance = serializers.DecimalField(max_digits=14, decimal_places=2)
    over_budget = serializers.BooleanField()
    is_complete = serializers.BooleanField()
    unknown_items = serializers.IntegerField()
    foreign_currency_items = serializers.IntegerField()
    estimate_items = serializers.IntegerField()
    demo_items = serializers.IntegerField()


class AlertSerializer(serializers.Serializer):
    level = serializers.ChoiceField(choices=["info", "warning", "danger"])
    message = serializers.CharField()


class ItineraryDetailSerializer(ItinerarySerializer):
    days = ItineraryDaySerializer(many=True, read_only=True)
    summary = serializers.SerializerMethodField()
    alerts = serializers.SerializerMethodField()

    class Meta(ItinerarySerializer.Meta):
        fields = ItinerarySerializer.Meta.fields + ("summary", "alerts")

    def get_summary(self, obj) -> CostSummarySerializer:
        summary = self.context["summary"]
        fields = [name for name in CostSummarySerializer().fields if name != "currency"]
        data = {name: getattr(summary, name) for name in fields}
        return CostSummarySerializer({**data, "currency": obj.trip.currency}).data

    def get_alerts(self, obj) -> AlertSerializer(many=True):
        return self.context["alerts"]


class ShareSerializer(serializers.Serializer):
    share_url = serializers.CharField()


class SharedItemSerializer(serializers.Serializer):
    title = serializers.CharField()
    category = serializers.ChoiceField(choices=Offer.Category.choices)
    start_time = serializers.TimeField(allow_null=True)
    end_time = serializers.TimeField(allow_null=True)
    address = serializers.CharField(allow_blank=True)
    cost = serializers.DecimalField(max_digits=14, decimal_places=2, allow_null=True)
    data_kind = serializers.ChoiceField(choices=Offer.DataKind.choices)
    source = serializers.CharField()
    retrieved_at = serializers.DateTimeField()


class SharedDaySerializer(serializers.Serializer):
    number = serializers.IntegerField()
    date = serializers.DateField()
    items = SharedItemSerializer(many=True)


class SharedItinerarySerializer(serializers.Serializer):
    name = serializers.CharField()
    destination = serializers.CharField()
    start_date = serializers.DateField()
    end_date = serializers.DateField()
    nights = serializers.IntegerField()
    travelers = serializers.IntegerField()
    currency = serializers.CharField()
    total = serializers.DecimalField(max_digits=14, decimal_places=2)
    per_person = serializers.DecimalField(max_digits=14, decimal_places=2)
    unknown_items = serializers.IntegerField()
    demo_items = serializers.IntegerField()
    days = SharedDaySerializer(many=True)


class AiRequestSerializer(serializers.Serializer):
    message = serializers.CharField(
        max_length=500, required=False, allow_blank=True, default="",
        help_text="Pedido opcional do viajante (ex.: \"quero um roteiro mais tranquilo\").",
    )


class AiActionSerializer(serializers.Serializer):
    """Mudança que a interface pode aplicar, após confirmação, pelos endpoints de edição do roteiro."""

    kind = serializers.ChoiceField(choices=["reschedule", "remove", "add"])
    item_id = serializers.IntegerField(allow_null=True)
    offer_id = serializers.IntegerField(allow_null=True)
    day_id = serializers.IntegerField(allow_null=True)
    start_time = serializers.CharField(allow_null=True)
    end_time = serializers.CharField(allow_null=True)
    description = serializers.CharField(help_text="Texto da confirmação, montado pelo servidor.")


class AiSuggestionSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=["reorder", "timing", "budget", "add_idea", "tip"])
    day = serializers.IntegerField(allow_null=True, help_text="Número do dia a que se refere, se houver.")
    item_id = serializers.IntegerField(allow_null=True, help_text="Item do roteiro a que se refere, se houver.")
    title = serializers.CharField()
    reason = serializers.CharField()
    action = AiActionSerializer(allow_null=True)


class AiResponseSerializer(serializers.Serializer):
    summary = serializers.CharField()
    suggestions = AiSuggestionSerializer(many=True)
    questions = serializers.ListField(child=serializers.CharField())
    disclaimer = serializers.CharField()
