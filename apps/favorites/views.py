from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Favorite
from .serializers import FavoriteCreateSerializer, FavoriteIdsSerializer, FavoriteSerializer
from .services import add_favorite, remove_favorite


@extend_schema(tags=["favorites"])
class FavoriteListView(generics.ListAPIView):
    """Favoritos do usuário (ofertas salvas), mais recentes primeiro."""

    serializer_class = FavoriteSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Favorite.objects.none()
        return Favorite.objects.filter(user=self.request.user).select_related("offer__trip")

    @extend_schema(summary="Favoritar oferta", request=FavoriteCreateSerializer, responses={201: FavoriteSerializer, 200: FavoriteSerializer})
    def post(self, request):
        payload = FavoriteCreateSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        favorite, created = add_favorite(request.user, payload.validated_data["offer"])
        return Response(FavoriteSerializer(favorite, context={"request": request}).data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


@extend_schema(tags=["favorites"])
class FavoriteIdsView(APIView):
    @extend_schema(summary="IDs das ofertas favoritadas (para marcar os corações)", responses=FavoriteIdsSerializer)
    def get(self, request):
        ids = Favorite.objects.filter(user=request.user).values_list("offer_id", flat=True)
        return Response({"offer_ids": list(ids)})


@extend_schema(tags=["favorites"])
class FavoriteDetailView(APIView):
    @extend_schema(summary="Desfavoritar oferta", responses={204: None})
    def delete(self, request, offer_id):
        remove_favorite(request.user, offer_id)
        return Response(status=status.HTTP_204_NO_CONTENT)
