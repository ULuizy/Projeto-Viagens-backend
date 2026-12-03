from django.urls import path

from . import views

urlpatterns = [
    path("trips/<int:trip_pk>/search/", views.TripSearchView.as_view(), name="trip-search"),
    path("search/<int:pk>/", views.SearchJobView.as_view(), name="search-job"),
    path("search/<int:pk>/offers/", views.SearchOffersView.as_view(), name="search-offers"),
    path("search/<int:pk>/more/", views.SearchMoreView.as_view(), name="search-more"),
    path("offers/<int:pk>/deals/", views.OfferDealsView.as_view(), name="offer-deals"),
    path("offers/<int:pk>/flight-options/", views.FlightOptionsView.as_view(), name="flight-options"),
    path("offers/<int:pk>/flight-book/", views.FlightBookView.as_view(), name="flight-book"),
    path("trips/<int:trip_pk>/bus-offers/", views.ManualBusOfferView.as_view(), name="manual-bus-offer"),
    path("offers/<int:pk>/", views.ManualOfferDetailView.as_view(), name="manual-offer"),
    path("routes/", views.RouteView.as_view(), name="route"),
    path("offers/<int:pk>/photo/", views.OfferPhotoView.as_view(), name="offer-photo"),
]
