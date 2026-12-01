from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import generics, mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.trips.models import Trip

from .models import Itinerary, ItineraryDay, ItineraryItem
from .serializers import (
    ItemMoveSerializer,
    ItineraryCreateSerializer,
    ItineraryDetailSerializer,
    ItineraryItemCreateSerializer,
    ItineraryItemSerializer,
    ItinerarySerializer,
)
from .services.alerts import build_alerts
from .services.costs import cost_summary
from .services.editing import add_offer, move_item, remove_item, update_item
from .services.generation import create_itinerary, generate_itinerary


def itinerary_detail_response(itinerary, request, status_code=status.HTTP_200_OK):
    """Roteiro completo com dias, itens, resumo de custos e alertas (sem consultas N+1)."""
    items_qs = ItineraryItem.objects.select_related("offer")
    days_qs = ItineraryDay.objects.prefetch_related(Prefetch("items", queryset=items_qs))
    itinerary = (
        Itinerary.objects.select_related("trip")
        .prefetch_related(Prefetch("days", queryset=days_qs))
        .get(pk=itinerary.pk)
    )
    items = [item for day in itinerary.days.all() for item in day.items.all()]
    summary = cost_summary(itinerary, items)
    context = {"request": request, "summary": summary, "alerts": build_alerts(itinerary, items, summary)}
    return Response(ItineraryDetailSerializer(itinerary, context=context).data, status=status_code)


@extend_schema(tags=["itineraries"])
class TripItinerariesView(generics.ListAPIView):
    """Roteiros de uma viagem do usuário."""

    serializer_class = ItinerarySerializer

    def get_trip(self):
        return get_object_or_404(Trip, pk=self.kwargs["trip_pk"], user=self.request.user)

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Itinerary.objects.none()
        return self.get_trip().itineraries.prefetch_related("days")

    @extend_schema(
        summary="Criar roteiro (automático ou vazio)",
        request=ItineraryCreateSerializer,
        responses={201: ItineraryDetailSerializer},
    )
    def post(self, request, trip_pk):
        trip = self.get_trip()
        payload = ItineraryCreateSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        name = payload.validated_data.get("name", "")
        builder = generate_itinerary if payload.validated_data["generate"] else create_itinerary
        return itinerary_detail_response(builder(trip, name), request, status.HTTP_201_CREATED)


@extend_schema(tags=["itineraries"])
class ItineraryViewSet(
    mixins.RetrieveModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet
):
    serializer_class = ItinerarySerializer
    http_method_names = ["get", "patch", "delete", "post"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):  # geração do schema OpenAPI
            return Itinerary.objects.none()
        return Itinerary.objects.filter(trip__user=self.request.user).prefetch_related("days")

    @extend_schema(responses=ItineraryDetailSerializer)
    def retrieve(self, request, *args, **kwargs):
        return itinerary_detail_response(self.get_object(), request)

    @extend_schema(
        summary="Adicionar oferta ao roteiro",
        request=ItineraryItemCreateSerializer,
        responses={201: ItineraryItemSerializer},
    )
    @action(detail=True, methods=["post"])
    def items(self, request, pk=None):
        itinerary = self.get_object()
        payload = ItineraryItemCreateSerializer(data=request.data, context={"itinerary": itinerary})
        payload.is_valid(raise_exception=True)
        data = dict(payload.validated_data)
        item = add_offer(data.pop("day"), data.pop("offer"), **data)
        return Response(ItineraryItemSerializer(item, context={"request": request}).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=["itineraries"])
class ItineraryItemViewSet(mixins.UpdateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """Editar, mover e remover itens dos roteiros do usuário."""

    serializer_class = ItineraryItemSerializer
    http_method_names = ["patch", "delete", "post"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return ItineraryItem.objects.none()
        return ItineraryItem.objects.filter(day__itinerary__trip__user=self.request.user).select_related(
            "offer", "day__itinerary__trip"
        )

    def perform_update(self, serializer):
        serializer.instance = update_item(serializer.instance, **serializer.validated_data)

    def perform_destroy(self, instance):
        remove_item(instance)

    @extend_schema(summary="Reordenar item no dia", request=ItemMoveSerializer, responses=ItineraryItemSerializer)
    @action(detail=True, methods=["post"])
    def move(self, request, pk=None):
        payload = ItemMoveSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        item = self.get_object()
        move_item(item, payload.validated_data["direction"])
        item.refresh_from_db()
        return Response(self.get_serializer(item).data)
