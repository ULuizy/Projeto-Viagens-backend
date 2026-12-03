from django.db import models


class SearchJob(models.Model):
    """
    Pesquisa assíncrona de uma viagem. O PostgreSQL é a fonte de verdade do estado;
    o Celery apenas executa. Resultados ficam disponíveis à medida que cada
    provedor termina (resultados parciais).
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Na fila"
        RUNNING = "running", "Pesquisando"
        COMPLETED = "completed", "Concluída"
        PARTIAL = "partial", "Concluída com falhas"
        FAILED = "failed", "Falhou"

    FINISHED = (Status.COMPLETED, Status.PARTIAL, Status.FAILED)

    trip = models.ForeignKey("trips.Trip", on_delete=models.CASCADE, related_name="search_jobs")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    categories = models.JSONField(default=list)
    # Pedidas, mas só pesquisadas quando o usuário abrir (SEARCH_ON_DEMAND_CATEGORIES).
    pending_categories = models.JSONField(default=list, blank=True)
    # Recibo da cota consumida, para devolver se a pesquisa falhar por inteiro.
    quota_day = models.DateField(null=True, blank=True, editable=False)
    quota_plan = models.CharField(max_length=10, blank=True, default="", editable=False)
    # [{"provider", "label", "categories", "status": ok|error|skipped, "count", "cached", "message"}]
    provider_results = models.JSONField(default=list, blank=True)
    offers_count = models.PositiveIntegerField(default=0)
    message = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["trip", "-created_at"])]

    def __str__(self):
        return f"Pesquisa {self.pk} ({self.get_status_display()})"

    @property
    def is_finished(self):
        return self.status in self.FINISHED


class Offer(models.Model):
    """
    Oferta padronizada retornada por um provedor para uma viagem.

    É imutável após a consulta: guarda a fonte, a moeda, a unidade de preço e a
    data da consulta. Ofertas usadas em roteiros são preservadas (histórico).
    """

    class Category(models.TextChoices):
        TRANSPORT = "transport", "Transporte"
        ACCOMMODATION = "accommodation", "Hospedagem"
        RESTAURANT = "restaurant", "Restaurante"
        ATTRACTION = "attraction", "Atração"

    class Kind(models.TextChoices):
        FLIGHT = "flight", "Avião"
        BUS = "bus", "Ônibus"
        HOTEL = "hotel", "Hotel"
        POUSADA = "pousada", "Pousada"
        HOSTEL = "hostel", "Hostel"
        APARTMENT = "apartment", "Apartamento / casa"
        RESTAURANT = "restaurant", "Restaurante"
        ATTRACTION = "attraction", "Atração"

    class Direction(models.TextChoices):
        OUTBOUND = "outbound", "Ida"
        RETURN = "return", "Volta"

    class DataKind(models.TextChoices):
        REAL = "real", "Preço real do fornecedor"
        ESTIMATE = "estimate", "Estimativa"
        DEMO = "demo", "Demonstração (fictício)"

    class PriceUnit(models.TextChoices):
        PER_PERSON = "per_person", "por pessoa"
        PER_NIGHT = "per_night", "por diária"
        PER_STAY = "per_stay", "pela estadia"
        PER_GROUP = "per_group", "para o grupo"

    trip = models.ForeignKey("trips.Trip", on_delete=models.CASCADE, related_name="offers")
    search_job = models.ForeignKey(
        SearchJob, on_delete=models.SET_NULL, null=True, blank=True, related_name="offers"
    )
    category = models.CharField(max_length=20, choices=Category.choices, db_index=True)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    direction = models.CharField(max_length=10, choices=Direction.choices, blank=True)
    data_kind = models.CharField(max_length=10, choices=DataKind.choices)

    provider = models.CharField("provedor", max_length=60)
    provider_label = models.CharField("fonte", max_length=120)
    external_id = models.CharField(max_length=200, blank=True)

    title = models.CharField("nome", max_length=200)
    description = models.TextField(blank=True)

    price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, default="BRL")
    price_unit = models.CharField(max_length=20, choices=PriceUnit.choices, default=PriceUnit.PER_PERSON)
    price_note = models.CharField("condições do preço", max_length=255, blank=True)

    rating = models.DecimalField(max_digits=3, decimal_places=2, null=True, blank=True)
    rating_count = models.PositiveIntegerField(null=True, blank=True)

    address = models.CharField("localização", max_length=255, blank=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    origin_name = models.CharField(max_length=120, blank=True)
    destination_name = models.CharField(max_length=120, blank=True)
    departure_at = models.DateTimeField(null=True, blank=True)
    arrival_at = models.DateTimeField(null=True, blank=True)
    duration_minutes = models.PositiveIntegerField(null=True, blank=True)

    opens_at = models.TimeField(null=True, blank=True)
    closes_at = models.TimeField(null=True, blank=True)
    visit_minutes = models.PositiveIntegerField("tempo médio de visita", null=True, blank=True)

    cuisine = models.CharField("tipo de comida", max_length=80, blank=True)
    tags = models.JSONField(default=list, blank=True)

    booking_url = models.URLField("link de compra/reserva", max_length=500, blank=True)
    # Foto fornecida pela fonte (quando os termos dela permitirem exibir). Vazio = a interface usa ilustração.
    image_url = models.URLField("foto", max_length=500, blank=True)
    retrieved_at = models.DateTimeField("consultado em")
    extra = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["category", "price"]
        verbose_name = "oferta"
        verbose_name_plural = "ofertas"
        indexes = [models.Index(fields=["trip", "category"])]

    def __str__(self):
        return f"{self.get_category_display()}: {self.title}"

    @property
    def is_demo(self):
        return self.data_kind == self.DataKind.DEMO

    @property
    def is_free(self):
        return self.price is not None and self.price == 0


class ProviderCall(models.Model):
    """
    Registro de cada chamada HTTP a um fornecedor externo (consumo e custo).

    Nunca guarda credenciais, URLs com parâmetros, cabeçalhos nem dados do usuário:
    só o fornecedor, a operação (nome fixo definido no código), o resultado e o tempo.
    Serve para respeitar cotas diárias e acompanhar o consumo no admin.
    """

    provider = models.CharField(max_length=60)
    operation = models.CharField(max_length=80)
    status_code = models.PositiveSmallIntegerField(null=True, blank=True)
    ok = models.BooleanField(default=False)
    duration_ms = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=120, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["provider", "created_at"])]
        verbose_name = "chamada a fornecedor"
        verbose_name_plural = "chamadas a fornecedores"

    def __str__(self):
        return f"{self.provider}/{self.operation} {self.status_code or self.error}"


class ProviderStatus(ProviderCall):
    """Atalho do admin para a página 'Estado das APIs' (não cria tabela: usa a de ProviderCall)."""

    class Meta:
        proxy = True
        verbose_name = "estado das APIs"
        verbose_name_plural = "estado das APIs"


class UsageCounter(models.Model):
    """Consumo diário de um usuário em ações que gastam APIs pagas (somado por período na cota do plano)."""

    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="usage")
    action = models.CharField("ação", max_length=20)
    day = models.DateField("dia")
    plan = models.CharField("plano", max_length=10, default="free")
    count = models.PositiveIntegerField("quantidade", default=0)

    class Meta:
        ordering = ["-day", "user_id", "action"]
        verbose_name = "consumo do usuário"
        verbose_name_plural = "consumo dos usuários"
        constraints = [models.UniqueConstraint(fields=["user", "action", "day", "plan"], name="unique_usage_per_day_plan")]

    def __str__(self):
        return f"{self.user_id} {self.action} {self.day}: {self.count}"
