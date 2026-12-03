from django.http import Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.exceptions import APIException, NotFound
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.reverse import reverse
from rest_framework.throttling import ScopedRateThrottle, UserRateThrottle
from rest_framework.views import APIView

from apps.trips.models import Trip

from apps.affiliates import services as affiliates

from apps.billing import services as billing

from .models import Offer, SearchJob
from .providers.base import ProviderError
from .selectors import HIGHLIGHT_CRITERIA, compare_offers
from .serializers import (
    FlightOptionsSerializer,
    ManualBusOfferSerializer,
    MyPlanSerializer,
    PendingCategoriesSerializer,
    OfferFilterSerializer,
    OfferListSerializer,
    OfferSerializer,
    PlansSerializer,
    PriceComparisonSerializer,
    SearchJobSerializer,
    RouteRequestSerializer,
    RouteSerializer,
    SearchRequestSerializer,
)
from .services import flights, hotels, manual, photos, routing, usage
from .services.search_jobs import fetch_pending, request_search


def _user_job(request, pk):
    return get_object_or_404(SearchJob.objects.select_related("trip"), pk=pk, trip__user=request.user)


@extend_schema(tags=["search"])
class TripSearchView(APIView):
    def get_throttles(self):
        if self.request.method == "POST":
            self.throttle_scope = "search"
            return [ScopedRateThrottle()]
        return [UserRateThrottle()]

    @extend_schema(
        summary="Iniciar pesquisa da viagem",
        request=SearchRequestSerializer,
        responses={202: SearchJobSerializer},
        description=(
            "Cria uma pesquisa assíncrona (ou devolve a que já está em andamento). Acompanhe em "
            "GET /api/v1/search/{id}/. 429 `plan_limit` quando a cota do plano acaba. Categorias sob demanda vêm em `pending_categories`."
        ),
    )
    def post(self, request, trip_pk):
        trip = get_object_or_404(Trip, pk=trip_pk, user=request.user)
        payload = SearchRequestSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        job = request_search(trip, request.user, payload.validated_data.get("categories"))
        return Response(SearchJobSerializer(job).data, status=status.HTTP_202_ACCEPTED)

    @extend_schema(
        summary="Última pesquisa da viagem",
        responses={200: SearchJobSerializer, 404: OpenApiResponse(description="Nenhuma pesquisa")},
    )
    def get(self, request, trip_pk):
        trip = get_object_or_404(Trip, pk=trip_pk, user=request.user)
        job = trip.search_jobs.order_by("-created_at").first()
        if job is None:
            raise Http404
        return Response(SearchJobSerializer(job).data)


@extend_schema(tags=["search"])
class SearchJobView(APIView):
    @extend_schema(summary="Status da pesquisa", responses=SearchJobSerializer)
    def get(self, request, pk):
        return Response(SearchJobSerializer(_user_job(request, pk)).data)


@extend_schema(tags=["plans"])
class PlansView(APIView):
    """Público: limites e preços de cada plano."""

    authentication_classes = []
    permission_classes = [AllowAny]

    @extend_schema(summary="Limites de cada plano", responses=PlansSerializer)
    def get(self, request):
        response = Response(PlansSerializer({**usage.public_plans(), "billing": billing.public_info()}).data)
        response["Cache-Control"] = "public, max-age=300"
        return response


@extend_schema(tags=["plans"])
class MyPlanView(APIView):
    @extend_schema(summary="Meu plano e o que já usei", responses=MyPlanSerializer)
    def get(self, request):
        return Response(MyPlanSerializer(usage.plan_status(request.user)).data)


@extend_schema(tags=["search"])
class SearchCategoriesView(APIView):
    @extend_schema(
        summary="Pesquisar categorias deixadas para depois",
        description="Mesma pesquisa: não consome cota. 409 se estiver em andamento ou se a viagem mudou.",
        request=PendingCategoriesSerializer,
        responses={202: SearchJobSerializer, 409: None},
    )
    def post(self, request, pk):
        job = _user_job(request, pk)
        payload = PendingCategoriesSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        job = fetch_pending(job, payload.validated_data["categories"])
        return Response(SearchJobSerializer(job).data, status=status.HTTP_202_ACCEPTED)


@extend_schema(tags=["search"])
class SearchOffersView(APIView):
    @extend_schema(
        summary="Comparar ofertas da pesquisa (inclusive parciais)",
        parameters=[OfferFilterSerializer],
        responses=OfferListSerializer,
    )
    def get(self, request, pk):
        job = _user_job(request, pk)
        params = OfferFilterSerializer(data=request.query_params)
        params.is_valid(raise_exception=True)
        offers = photos.mark_deferred(compare_offers(job, **params.validated_data))
        return Response(
            {"highlight_criteria": HIGHLIGHT_CRITERIA, "results": OfferSerializer(offers, many=True, context={"request": request}).data}
        )


class SourceFailed(APIException):
    status_code = status.HTTP_502_BAD_GATEWAY
    default_code = "source_failed"


class AlreadyLoading(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_code = "already_loading"
    default_detail = "Os próximos resultados já estão sendo carregados."


@extend_schema(tags=["search"])
class SearchMoreView(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "search"

    @extend_schema(
        summary="Carregar mais hospedagens", request=None, responses=SearchJobSerializer,
        description="Busca a próxima página na fonte (uma consulta) e acrescenta as ofertas à pesquisa.",
    )
    def post(self, request, pk):
        job = _user_job(request, pk)
        try:
            job = hotels.load_more(job, request.user)
        except hotels.HotelsUnavailable:
            raise NotFound("Não há mais resultados nesta pesquisa.") from None
        except hotels.LoadInProgress:
            raise AlreadyLoading from None
        except ProviderError as exc:
            raise SourceFailed(str(exc)) from None
        return Response(SearchJobSerializer(job).data)


@extend_schema(tags=["search"])
class OfferDealsView(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "deals"

    @extend_schema(
        summary="Comparar preços de uma hospedagem entre sites", request=None, responses=PriceComparisonSerializer,
        description="Consulta os detalhes da propriedade na fonte (uma consulta, com cache). Não altera a oferta.",
    )
    def post(self, request, pk):
        offer = get_object_or_404(Offer.objects.select_related("trip"), pk=pk, trip__user=request.user)
        try:
            retrieved_at, deals = hotels.compare_prices(offer, request.user)
        except hotels.HotelsUnavailable:
            raise NotFound("Esta oferta não tem comparação de preços.") from None
        except ProviderError as exc:
            raise SourceFailed(str(exc)) from None
        offer.extra = {**offer.extra, "deals": deals}  # só em memória: casa a linha do parceiro com os sites listados
        return Response(PriceComparisonSerializer({
            "retrieved_at": retrieved_at, "deals": deals,
            "booking_links": affiliates.booking_links(offer, request.user, request),
        }).data)


@extend_schema(tags=["search"])
class FlightOptionsView(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "deals"

    @extend_schema(
        summary="Onde comprar um voo", request=None, responses=FlightOptionsSerializer,
        description="Consulta os vendedores do voo escolhido (uma consulta, cache de 30 min). Entra na cota `deals`.",
    )
    def post(self, request, pk):
        offer = get_object_or_404(Offer.objects.select_related("trip"), pk=pk, trip__user=request.user)
        try:
            result = flights.booking_options(offer, request.user)
        except flights.Unavailable:
            raise NotFound("Esta oferta não tem opções de compra.") from None
        except ProviderError:
            raise SourceFailed("Não foi possível obter as opções de compra. Pesquise a viagem novamente.") from None
        path = reverse("flight-book", args=[offer.pk], request=request)
        options = [{**o, "url": f"{path}?t={o['token']}"} for o in result["options"]]
        return Response(FlightOptionsSerializer({**result, "options": options}).data)


@extend_schema(tags=["search"], exclude=True)
class FlightBookView(APIView):
    """Abre o vendedor do voo. Público, mas só com link assinado e temporário."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "photo"

    def get(self, request, pk):
        page = flights.redirect_page(pk, request.query_params.get("t", ""))
        if page is None:
            response = HttpResponse("Este link venceu. Volte ao TripRoteiro e consulte as opções de compra de novo.",
                                    status=410, content_type="text/plain; charset=utf-8")
        else:
            response = HttpResponse(page)
        response["Cache-Control"] = "no-store"
        return response


@extend_schema(tags=["search"])
class ManualBusOfferView(APIView):
    @extend_schema(summary="Registrar passagem de ônibus encontrada", request=ManualBusOfferSerializer, responses={201: OfferSerializer})
    def post(self, request, trip_pk):
        trip = get_object_or_404(Trip, pk=trip_pk, user=request.user)
        payload = ManualBusOfferSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        offer = manual.create_bus_offer(trip, payload.validated_data)
        return Response(OfferSerializer(offer, context={"request": request}).data, status=status.HTTP_201_CREATED)


class OfferInUse(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_code = "offer_in_use"
    default_detail = "Esta passagem está em um roteiro. Remova-a do roteiro antes de excluir."


@extend_schema(tags=["search"])
class ManualOfferDetailView(APIView):
    @extend_schema(summary="Excluir passagem informada", responses={204: None, 409: None})
    def delete(self, request, pk):
        offer = get_object_or_404(Offer, pk=pk, trip__user=request.user, provider=manual.PROVIDER)
        try:
            manual.delete_offer(offer)
        except manual.InUse:
            raise OfferInUse from None
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema(tags=["search"], exclude=True)
class OfferPhotoView(APIView):
    """Redireciona para a foto da oferta no fornecedor. Público, mas só com link assinado e com limite de uso."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "photo"

    def get(self, request, pk):
        if not photos.token_is_valid(request.query_params.get("t", ""), pk):
            raise Http404
        offer = get_object_or_404(Offer, pk=pk)
        try:
            index = int(request.query_params.get("i", 0))
            uri = photos.resolve_photo_uri(offer, index, photos.clamp_width(request.query_params.get("w")))
        except (ProviderError, ValueError):
            raise Http404 from None
        response = HttpResponseRedirect(uri)
        response["Cache-Control"] = "private, max-age=600"
        return response


@extend_schema(tags=["search"])
class RouteView(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "routes"

    @extend_schema(
        summary="Distância e tempo de deslocamento entre dois pontos",
        parameters=[RouteRequestSerializer],
        responses=RouteSerializer,
        description="Usa os provedores de rota ativos; sem nenhum, devolve estimativa em linha reta (estimated=true).",
    )
    def get(self, request):
        params = RouteRequestSerializer(data=request.query_params)
        params.is_valid(raise_exception=True)
        d = params.validated_data
        result = routing.get_route(
            (d["origin_lat"], d["origin_lng"]), (d["destination_lat"], d["destination_lng"]), d["mode"]
        )
        return Response(RouteSerializer(result.__dict__).data)
