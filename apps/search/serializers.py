from django.db.models import Count
from rest_framework import serializers

from .models import Offer, SearchJob
from .selectors import HIGHLIGHT_CRITERIA, SORT_OPTIONS
from .services import photos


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
    image_url = serializers.SerializerMethodField(help_text="Primeira foto (atalho para images[0].url).")
    image_credit = serializers.SerializerMethodField(help_text="Crédito da primeira foto.")
    image_credit_url = serializers.SerializerMethodField()
    images = serializers.SerializerMethodField(help_text="Galeria: 1 a PLACE_PHOTOS_MAX fotos com crédito, na ordem de exibição.")
    is_affiliate = serializers.SerializerMethodField(help_text="O link de reserva gera comissão (link de parceiro).")
    departure_local = serializers.SerializerMethodField()
    arrival_local = serializers.SerializerMethodField()
    departure_airport = serializers.SerializerMethodField()
    arrival_airport = serializers.SerializerMethodField()

    class Meta:
        model = Offer
        exclude = ("trip", "extra")

    def _images(self, offer):
        cache = self.context.setdefault("_images", {})
        if offer.pk not in cache:
            cache[offer.pk] = photos.photo_entries(offer, self.context.get("request"))
        return cache[offer.pk]

    def get_images(self, offer) -> list[dict[str, str]]:
        return self._images(offer)

    def get_image_url(self, offer) -> str:
        images = self._images(offer)
        return images[0]["url"] if images else ""

    def get_image_credit(self, offer) -> str:
        images = self._images(offer)
        return images[0]["credit"] if images else ""

    def get_image_credit_url(self, offer) -> str:
        images = self._images(offer)
        return images[0]["credit_url"] if images else ""

    def get_is_affiliate(self, offer) -> bool:
        return bool(offer.extra.get("affiliate"))

    def get_departure_local(self, offer) -> str:
        return offer.extra.get("departure_local", "")

    def get_arrival_local(self, offer) -> str:
        return offer.extra.get("arrival_local", "")

    def get_departure_airport(self, offer) -> str:
        return offer.extra.get("departure_airport", "")

    def get_arrival_airport(self, offer) -> str:
        return offer.extra.get("arrival_airport", "")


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


class RouteRequestSerializer(serializers.Serializer):
    origin_lat = serializers.FloatField(min_value=-90, max_value=90)
    origin_lng = serializers.FloatField(min_value=-180, max_value=180)
    destination_lat = serializers.FloatField(min_value=-90, max_value=90)
    destination_lng = serializers.FloatField(min_value=-180, max_value=180)
    mode = serializers.ChoiceField(choices=["drive", "walk"], default="drive")


class RouteSerializer(serializers.Serializer):
    distance_m = serializers.IntegerField()
    duration_s = serializers.IntegerField()
    provider = serializers.CharField(help_text="Fonte da rota ou 'estimate' (linha reta com fator de desvio).")
    estimated = serializers.BooleanField(help_text="True quando não é uma rota real, só uma estimativa.")
