"""Economia de chamadas: repetições, cotas, categorias de preço, licenças e links de foto (HTTP simulado)."""

from dataclasses import replace
from unittest import mock

from django.test import override_settings
from django.urls import reverse

from apps.search.images.wikimedia import is_free_license
from apps.search.models import ProviderCall, SearchJob, UsageCounter
from apps.search.providers.accommodations.serpapi import SerpApiHotelProvider
from apps.search.providers.attractions.google_places import GooglePlacesAttractionProvider
from apps.search.providers.base import ProviderError, SearchQuery
from apps.search.providers.restaurants.google_places import GooglePlacesRestaurantProvider
from apps.search.services import cache as search_cache, geocoding, http, photos
from common.testing import APITestBase, make_trip, make_user

from .test_hotels import serpapi
from .test_providers import HTTP, FakeResponse, router


class RepeatedSearchTests(APITestBase):
    def setUp(self):
        super().setUp()
        self.user = self.login(make_user())
        self.trip = make_trip(self.user)
        self.url = reverse("trip-search", args=[self.trip.pk])

    def test_a_running_search_is_reused_instead_of_queried_again(self):
        first = self.client.post(self.url).json()  # sem commit no teste: continua na fila
        second = self.client.post(self.url).json()
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(SearchJob.objects.count(), 1)
        self.assertEqual(UsageCounter.objects.get(action="search").count, 1)

    def test_editing_the_trip_allows_a_new_search(self):
        first = self.client.post(self.url).json()
        self.trip.travelers = 4
        self.trip.save()
        self.assertNotEqual(self.client.post(self.url).json()["id"], first["id"])

    @override_settings(PLAN_LIMITS={"free": {"search": 1}, "pass": {}, "agency": {}})
    def test_free_users_stop_at_the_plan_limit_and_staff_do_not(self):
        self.assertEqual(self.client.post(self.url).status_code, 202)
        SearchJob.objects.update(status="completed")
        refused = self.client.post(self.url)
        self.assertEqual((refused.status_code, refused.json()["code"]), (429, "plan_limit"))
        self.trip.delete()  # excluir a viagem não devolve a cota
        other = make_trip(self.user)
        self.assertEqual(self.client.post(reverse("trip-search", args=[other.pk])).status_code, 429)
        self.user.is_staff = True
        self.user.save()
        self.assertEqual(self.client.post(reverse("trip-search", args=[other.pk])).status_code, 202)

    def test_hotel_cache_ignores_what_does_not_change_the_result(self):
        query, provider = SearchQuery.from_trip(self.trip), SerpApiHotelProvider()
        key = search_cache.cache_key(provider, query, ["accommodation"])
        same = replace(query, origin="Recife", interests=("beach",))
        self.assertEqual(search_cache.cache_key(provider, same, ["accommodation"]), key)
        self.assertNotEqual(search_cache.cache_key(provider, replace(query, travelers=5), ["accommodation"]), key)


@override_settings(SEARCH_PROVIDERS=["serpapi_hotels"], SERPAPI_API_KEY="k", PROVIDER_DAILY_LIMITS={}, PLAN_LIMITS={"free": {"deals": 1}})
class DealsLimitTests(APITestBase):
    def test_cached_comparison_is_free_and_failures_are_refunded(self):
        user = self.login(make_user())
        trip = make_trip(user, destination="Salvador")
        with mock.patch(HTTP, router({"serpapi.com": serpapi})):
            self.run_search(trip, ["accommodation"])
        first, second = trip.offers.order_by("title")
        url = reverse("offer-deals", args=[first.pk])
        with mock.patch(HTTP, router({"serpapi.com": FakeResponse(payload={"error": "x"})})):
            self.assertEqual(self.client.post(url).status_code, 502)
        self.assertEqual(UsageCounter.objects.get(action="deals").count, 0)
        with mock.patch(HTTP, router({"serpapi.com": serpapi})):
            self.assertEqual([self.client.post(url).status_code for _ in range(2)], [200, 200])
            self.assertEqual(self.client.post(reverse("offer-deals", args=[second.pk])).status_code, 429)


@override_settings(GOOGLE_MAPS_API_KEY="g", PROVIDER_DAILY_LIMITS={}, GOOGLE_PLACES_TIER="enterprise",
                   GOOGLE_PLACES_ATTRACTIONS_TIER="pro", WIKIMEDIA_PHOTOS=False)
class FieldMaskTests(APITestBase):
    def mask(self, provider):
        calls = []
        query = SearchQuery.from_trip(make_trip(make_user(f"u{provider.name}")))
        with mock.patch(HTTP, router({"places.googleapis.com": FakeResponse(payload={"places": []})}, calls)):
            provider.search(query, set(provider.categories), 5)
        return calls[0][2]["headers"]["X-Goog-FieldMask"]

    def test_attractions_ask_only_pro_fields_and_restaurants_keep_ratings(self):
        attractions = self.mask(GooglePlacesAttractionProvider())
        for field in ("rating", "userRatingCount", "priceRange", "websiteUri", "regularOpeningHours"):
            self.assertNotIn(field, attractions)
        self.assertIn("places.rating", self.mask(GooglePlacesRestaurantProvider()))


@override_settings(PROVIDER_DAILY_LIMITS={}, PROVIDER_AUTH_BLOCK_SECONDS=600)
class RefusedCredentialTests(APITestBase):
    def test_a_refused_credential_stops_further_calls_until_a_successful_ping(self):
        call = lambda op="search": http.request_json("x", op, "GET", "https://x.test/", attempts=1)  # noqa: E731
        with mock.patch(HTTP, router({"x.test": FakeResponse(403)})):
            for _ in range(3):
                self.assertRaises(ProviderError, call)
        self.assertEqual(ProviderCall.objects.count(), 1)
        with mock.patch(HTTP, router({"x.test": FakeResponse(payload={})})):
            call("ping")
            call()
        self.assertEqual(ProviderCall.objects.count(), 3)

    @override_settings(GOOGLE_MAPS_API_KEY="g", GEOCODING_PROVIDER="", OSM_CONTACT="c@example.com")
    def test_denied_google_geocoding_falls_back_to_nominatim_and_is_logged_as_failure(self):
        routes = {
            "maps.googleapis.com": FakeResponse(payload={"status": "REQUEST_DENIED"}),
            "nominatim": FakeResponse(payload=[{"display_name": "Salvador, BA", "lat": "-12.9", "lon": "-38.5"}]),
        }
        with mock.patch(HTTP, router(routes)):
            self.assertEqual(geocoding.geocode("Salvador").name, "Salvador")
        self.assertFalse(ProviderCall.objects.get(provider="google_geocoding").ok)


class PhotoTests(APITestBase):
    def test_only_licenses_that_allow_commercial_use(self):
        for name in ("CC0", "CC BY 2.0", "CC BY-SA 4.0", "CC BY-SA 3.0 br", "Public domain"):
            self.assertTrue(is_free_license(name), name)
        for name in ("", "CC BY-NC 4.0", "CC BY-ND 2.0", "CC BY-NC-SA 3.0", "Fair use", "GFDL"):
            self.assertFalse(is_free_license(name), name)

    @override_settings(PROVIDER_PHOTO_URL_TTL=3600)
    def test_photo_link_is_stable_within_the_window_and_expires(self):
        with mock.patch("apps.search.services.photos.time.time", return_value=7200):
            token = photos.photo_token(5)
        with mock.patch("apps.search.services.photos.time.time", return_value=10000):
            self.assertEqual(photos.photo_token(5), token)
            self.assertTrue(photos.token_is_valid(token, 5))
            self.assertFalse(photos.token_is_valid(token, 6))
        with mock.patch("apps.search.services.photos.time.time", return_value=15000):
            self.assertFalse(photos.token_is_valid(token, 5))
