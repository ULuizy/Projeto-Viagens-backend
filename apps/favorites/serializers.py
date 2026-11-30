from rest_framework import serializers

from apps.search.models import Offer
from apps.search.serializers import OfferSerializer
from apps.trips.models import Trip

from .models import Favorite


class FavoriteTripSerializer(serializers.ModelSerializer):
    class Meta:
        model = Trip
        fields = ("id", "origin", "destination", "start_date", "end_date")


class FavoriteSerializer(serializers.ModelSerializer):
    offer = OfferSerializer(read_only=True)
    trip = FavoriteTripSerializer(source="offer.trip", read_only=True)

    class Meta:
        model = Favorite
        fields = ("id", "offer", "trip", "created_at")


class FavoriteCreateSerializer(serializers.Serializer):
    offer = serializers.PrimaryKeyRelatedField(queryset=Offer.objects.select_related("trip"))


class FavoriteIdsSerializer(serializers.Serializer):
    offer_ids = serializers.ListField(child=serializers.IntegerField())
