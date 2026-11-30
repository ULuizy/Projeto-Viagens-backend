from django.urls import path
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register("itineraries", views.ItineraryViewSet, basename="itinerary")
router.register("itinerary-items", views.ItineraryItemViewSet, basename="itinerary-item")

urlpatterns = [
    path("trips/<int:trip_pk>/itineraries/", views.TripItinerariesView.as_view(), name="trip-itineraries"),
    *router.urls,
]
