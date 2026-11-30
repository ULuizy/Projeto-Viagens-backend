from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import viewsets

from .models import Trip
from .serializers import TripSerializer


@extend_schema_view(
    list=extend_schema(summary="Listar viagens do usuário (histórico)"),
    create=extend_schema(summary="Criar viagem"),
    retrieve=extend_schema(summary="Detalhar viagem"),
    update=extend_schema(summary="Atualizar viagem"),
    partial_update=extend_schema(summary="Atualizar parcialmente a viagem"),
    destroy=extend_schema(summary="Excluir viagem, pesquisas e roteiros"),
)
@extend_schema(tags=["trips"])
class TripViewSet(viewsets.ModelViewSet):
    serializer_class = TripSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):  # geração do schema OpenAPI
            return Trip.objects.none()
        return Trip.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)
