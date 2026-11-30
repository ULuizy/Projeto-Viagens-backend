from django.http import Http404
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle, UserRateThrottle
from rest_framework.views import APIView

from apps.trips.models import Trip

from .models import SearchJob
from .selectors import HIGHLIGHT_CRITERIA, compare_offers
from .serializers import (
    OfferFilterSerializer,
    OfferListSerializer,
    OfferSerializer,
    SearchJobSerializer,
    SearchRequestSerializer,
)
from .services.search_jobs import start_search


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
        description="Cria uma pesquisa assíncrona. Acompanhe em GET /api/v1/search/{id}/.",
    )
    def post(self, request, trip_pk):
        trip = get_object_or_404(Trip, pk=trip_pk, user=request.user)
        payload = SearchRequestSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        job = start_search(trip, payload.validated_data.get("categories"))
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
        offers = compare_offers(job, **params.validated_data)
        return Response(
            {"highlight_criteria": HIGHLIGHT_CRITERIA, "results": OfferSerializer(offers, many=True).data}
        )
