from django.db.models import Count
from rest_framework import serializers

from .models import Offer, SearchJob
from .selectors import HIGHLIGHT_CRITERIA, SORT_OPTIONS


class OfferSerializer(serializers.ModelSerializer):
    """Oferta padronizada. `data_kind` distingue preço real, estimativa e demonstração."""

    estimated_total = serializers.DecimalField(
        max_digits=14, decimal_places=2, read_only=True, allow_null=True, required=False,
        help_text="Custo estimado para a viagem inteira (considera viajantes e diárias).",
    )
    highlights = serializers.ListField(
        child=serializers.ChoiceField(choices=list(HIGHLIGHT_CRITERIA)), read_only=True, required=False
    )
    is_stale = serializers.BooleanField(read_only=True, required=False)

    class Meta:
        model = Offer
        exclude = ("trip", "extra")


class OfferListSerializer(serializers.Serializer):
    highlight_criteria = serializers.DictField(child=serializers.CharField())
    results = OfferSerializer(many=True)


class ProviderResultSerializer(serializers.Serializer):
    provider = serializers.CharField()
    label = serializers.CharField()
    categories = serializers.ListField(child=serializers.ChoiceField(choices=Offer.Category.choices))
    status = serializers.ChoiceField(choices=["ok", "error", "skipped"])
    count = serializers.IntegerField()
    cached = serializers.BooleanField()
    message = serializers.CharField(allow_blank=True)


class SearchJobSerializer(serializers.ModelSerializer):
    provider_results = ProviderResultSerializer(many=True, read_only=True)
    category_counts = serializers.SerializerMethodField()
    contains_demo = serializers.SerializerMethodField()
    is_finished = serializers.BooleanField(read_only=True)

    class Meta:
        model = SearchJob
        fields = (
            "id", "trip", "status", "categories", "provider_results", "offers_count", "category_counts",
            "contains_demo", "is_finished", "message", "created_at", "started_at", "finished_at",
        )
        read_only_fields = fields

    def get_category_counts(self, job) -> dict[str, int]:
        counts = dict(job.offers.values_list("category").order_by().annotate(n=Count("id")))
        return {category: counts.get(category, 0) for category in Offer.Category.values}

    def get_contains_demo(self, job) -> bool:
        return job.offers.filter(data_kind=Offer.DataKind.DEMO).exists()


class SearchRequestSerializer(serializers.Serializer):
    categories = serializers.ListField(
        child=serializers.ChoiceField(choices=Offer.Category.choices), required=False, allow_empty=False
    )


class OfferFilterSerializer(serializers.Serializer):
    category = serializers.ChoiceField(choices=Offer.Category.choices)
    sort = serializers.ChoiceField(choices=list(SORT_OPTIONS.items()), default="price")
    kind = serializers.ChoiceField(choices=Offer.Kind.choices, required=False)
    direction = serializers.ChoiceField(choices=Offer.Direction.choices, required=False)
    max_price = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0, required=False)
    min_rating = serializers.DecimalField(max_digits=3, decimal_places=2, min_value=0, max_value=5, required=False)
