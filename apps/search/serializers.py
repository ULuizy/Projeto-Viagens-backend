from django.db.models import Count
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.affiliates import services as affiliates
from apps.billing.serializers import BillingInfoSerializer

from .models import Offer, SearchJob
from .selectors import HIGHLIGHT_CRITERIA, SORT_OPTIONS, job_offers
from .services import hotels, manual, photos


class BookingLinkSerializer(serializers.Serializer):
    """Botão de reserva de um parceiro de afiliados. Só a compra no parceiro; o TripRoteiro não vende."""

    partner = serializers.CharField()
    label = serializers.CharField(help_text="Nome do parceiro, ex.: Hoteis.com.")
    url = serializers.CharField(help_text="Link de saída do TripRoteiro: registra o clique e redireciona ao parceiro.")
    price_per_night = serializers.DecimalField(
        max_digits=12, decimal_places=2, allow_null=True,
        help_text="Diária que a fonte informou para ESTE parceiro; nulo se ela não trouxe o preço dele.",
    )
    matches_property = serializers.BooleanField(
        help_text="True: o link leva à hospedagem, que o parceiro lista ('Reservar'). False: consulta no destino ('Consultar').",
    )
    listed_source = serializers.CharField(
        allow_blank=True, help_text="Nome do parceiro entre os sites da oferta (para casar com `deals`); vazio se não listado.",
    )
    free_cancellation = serializers.BooleanField()
    disclosure = serializers.CharField(help_text="Aviso de comissão a exibir junto ao botão.")


class ComparedDealSerializer(serializers.Serializer):
    source = serializers.CharField(help_text="Site de reservas.")
    rate_per_night = serializers.DecimalField(max_digits=12, decimal_places=2)
    free_cancellation = serializers.BooleanField()
    url = serializers.CharField(allow_blank=True, help_text="Link do Google para o site (sem comissão); vazio se não veio.")


class PriceComparisonSerializer(serializers.Serializer):
    retrieved_at = serializers.DateTimeField()
    deals = ComparedDealSerializer(many=True)
    booking_links = BookingLinkSerializer(many=True)


class FlightOptionSerializer(serializers.Serializer):
    seller = serializers.CharField(help_text="Quem vende: companhia ou agência.")
    is_airline = serializers.BooleanField()
    title = serializers.CharField(allow_blank=True, help_text="Nome da tarifa, quando informado.")
    total_price = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True, help_text="Total para os passageiros consultados.")
    url = serializers.CharField(help_text="Link temporário (30 min) que abre o vendedor com o voo escolhido.")


class FlightOptionsSerializer(serializers.Serializer):
    retrieved_at = serializers.DateTimeField()
    passengers = serializers.IntegerField()
    options = FlightOptionSerializer(many=True)


class PlanLimitsSerializer(serializers.Serializer):
    searches = serializers.IntegerField(allow_null=True)
    comparisons = serializers.IntegerField(allow_null=True)
    ai = serializers.IntegerField(allow_null=True)


class PlansSerializer(serializers.Serializer):
    free = PlanLimitsSerializer()
    pass_plan = PlanLimitsSerializer()
    agency = PlanLimitsSerializer()
    pass_days = serializers.IntegerField()
    email_verification_required = serializers.BooleanField()
    billing = BillingInfoSerializer()


class PlanUsageSerializer(serializers.Serializer):
    action = serializers.CharField()
    label = serializers.CharField()
    used = serializers.IntegerField()
    limit = serializers.IntegerField(allow_null=True)


class MyPlanSerializer(serializers.Serializer):
    plan = serializers.CharField()
    label = serializers.CharField()
    unlimited = serializers.BooleanField()
    expires_at = serializers.DateTimeField(allow_null=True)
    renews_on = serializers.DateField(allow_null=True)
    items = PlanUsageSerializer(many=True)


class PendingCategoriesSerializer(serializers.Serializer):
    categories = serializers.ListField(child=serializers.ChoiceField(choices=Offer.Category.choices), allow_empty=False)


class ManualBusOfferSerializer(serializers.Serializer):
    direction = serializers.ChoiceField(choices=Offer.Direction.choices)
    company = serializers.CharField(max_length=120)
    price = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0, help_text="Preço por pessoa, em reais.")
    departure_at = serializers.DateTimeField(required=False, allow_null=True)
    arrival_at = serializers.DateTimeField(required=False, allow_null=True)
    booking_url = serializers.URLField(required=False, allow_blank=True, max_length=500)

    def validate_booking_url(self, value):
        if value and not value.lower().startswith("https://"):
            raise serializers.ValidationError("Use um endereço que comece com https://.")
        return value

    def validate(self, attrs):
        departure, arrival = attrs.get("departure_at"), attrs.get("arrival_at")
        if departure and arrival and arrival <= departure:
            raise serializers.ValidationError({"arrival_at": "A chegada deve ser depois da partida."})
        return attrs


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
    stops = serializers.SerializerMethodField(help_text="Voos: número de escalas (0 = direto); nulo se desconhecido.")
    airlines = serializers.SerializerMethodField(help_text="Voos: companhias do itinerário.")
    flight_numbers = serializers.SerializerMethodField(help_text="Voos: números dos voos, quando informados pela fonte.")
    amenities = serializers.SerializerMethodField(help_text="Hospedagens: comodidades informadas pela fonte.")
    deals = serializers.SerializerMethodField(help_text="Hospedagens: diária de cada site de reservas, da mais barata à mais cara.")
    stay_total = serializers.SerializerMethodField(help_text="Hospedagens: menor total da estadia, quando informado.")
    booking_links = serializers.SerializerMethodField(help_text="Hospedagens: botões de reserva de parceiros de afiliados.")
    price_level = serializers.SerializerMethodField(help_text="Voos: avaliação do preço pelo Google Flights (low, typical, high), se informada.")
    has_booking_options = serializers.SerializerMethodField(help_text="Voos: dá para consultar vendedores e link direto.")
    is_manual = serializers.SerializerMethodField(help_text="Informada pelo próprio usuário (pode ser excluída).")
    defer_image = serializers.BooleanField(
        read_only=True, default=False, help_text="Em listas: não carregar a foto (custa uma consulta) antes de abrir os detalhes.",
    )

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

    def get_stops(self, offer) -> int | None:
        return offer.extra.get("stops")

    def get_airlines(self, offer) -> list[str]:
        return offer.extra.get("airlines", [])

    def get_flight_numbers(self, offer) -> list[str]:
        return offer.extra.get("flight_numbers", [])

    def get_amenities(self, offer) -> list[str]:
        return offer.extra.get("amenities", [])

    def get_deals(self, offer) -> list[dict]:
        return offer.extra.get("deals", [])

    def get_stay_total(self, offer) -> str:
        return offer.extra.get("stay_total", "")

    @extend_schema_field(BookingLinkSerializer(many=True))
    def get_booking_links(self, offer):
        if offer.category != Offer.Category.ACCOMMODATION:
            return []
        request = self.context.get("request")
        return BookingLinkSerializer(affiliates.booking_links(offer, getattr(request, "user", None), request), many=True).data

    def get_has_booking_options(self, offer) -> bool:
        return bool(offer.extra.get("booking"))

    def get_is_manual(self, offer) -> bool:
        return offer.provider == manual.PROVIDER

    def get_price_level(self, offer) -> str:
        return offer.extra.get("price_level", "")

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
    pending_categories = serializers.ListField(
        child=serializers.ChoiceField(choices=Offer.Category.choices), read_only=True,
        help_text="Pedidas e ainda não buscadas: POST /search/{id}/categories/ (não consome cota).",
    )
    has_more_accommodations = serializers.SerializerMethodField(
        help_text="Há mais hospedagens a carregar em POST /search/{id}/more/ (uma consulta à fonte).",
    )

    class Meta:
        model = SearchJob
        fields = (
            "id", "trip", "status", "categories", "pending_categories", "provider_results", "offers_count", "category_counts",
            "contains_demo", "is_finished", "has_more_accommodations", "message", "created_at", "started_at", "finished_at",
        )
        read_only_fields = fields

    def get_category_counts(self, job) -> dict[str, int]:
        counts = dict(job_offers(job).values_list("category").order_by().annotate(n=Count("id")))
        return {category: counts.get(category, 0) for category in Offer.Category.values}

    def get_has_more_accommodations(self, job) -> bool:
        return hotels.next_page_record(job) is not None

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
    max_stops = serializers.IntegerField(min_value=0, max_value=5, required=False, help_text="Voos: máximo de escalas (0 = só diretos).")
    airline = serializers.CharField(max_length=60, required=False, help_text="Voos: parte do nome da companhia.")
    max_duration = serializers.IntegerField(min_value=1, required=False, help_text="Transporte: duração máxima em minutos.")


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
