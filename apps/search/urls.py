from django.urls import path

from . import views

urlpatterns = [
    path("trips/<int:trip_pk>/search/", views.TripSearchView.as_view(), name="trip-search"),
    path("search/<int:pk>/", views.SearchJobView.as_view(), name="search-job"),
    path("search/<int:pk>/offers/", views.SearchOffersView.as_view(), name="search-offers"),
]
