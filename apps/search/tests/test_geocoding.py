"""Geocodificação: Google Geocoding API (com chave) ou Nominatim. Nenhum teste acessa a internet."""

from unittest import mock

from django.test import override_settings

from apps.search.providers.base import ProviderError, TemporaryProviderError
from apps.search.services import geocoding
from common.testing import APITestBase

from .test_providers import HTTP, SECRET, FakeResponse, router

GOOGLE_OK = {
    "status": "OK",
    "results": [{
        "formatted_address": "Salvador - BA, Brasil",
        "address_components": [{"long_name": "Salvador", "types": ["locality", "political"]}],
        "geometry": {"location": {"lat": -12.9777, "lng": -38.5016}},
    }],
}


@override_settings(GOOGLE_MAPS_API_KEY=SECRET, GEOCODING_PROVIDER="", OSM_CONTACT="")
class GoogleGeocodingTests(APITestBase):
    def test_google_is_used_when_there_is_a_key(self):
        self.assertEqual(geocoding.provider_name(), "google")
        calls = []
        with mock.patch(HTTP, side_effect=router({"geocode/json": FakeResponse(200, GOOGLE_OK)}, calls)):
            place = geocoding.geocode("Salvador")
        self.assertEqual((place.name, place.latitude, place.longitude), ("Salvador", -12.9777, -38.5016))
        params = calls[0][2]["params"]
        self.assertEqual((params["components"], params["language"], params["address"]), ("country:BR", "pt-BR", "Salvador"))

    def test_result_is_cached(self):
        calls = []
        with mock.patch(HTTP, side_effect=router({"geocode/json": FakeResponse(200, GOOGLE_OK)}, calls)):
            geocoding.geocode("Salvador")
            geocoding.geocode("  salvador ")
        self.assertEqual(len(calls), 1)

    def test_zero_results_returns_none_and_is_cached(self):
        calls = []
        with mock.patch(HTTP, side_effect=router({"geocode/json": FakeResponse(200, {"status": "ZERO_RESULTS", "results": []})}, calls)):
            self.assertIsNone(geocoding.geocode("Lugar Inexistente"))
            self.assertIsNone(geocoding.geocode("Lugar Inexistente"))
        self.assertEqual(len(calls), 1)

    @override_settings(PROVIDER_AUTH_BLOCK_SECONDS=0, OSM_CONTACT="")
    def test_request_denied_and_quota_errors_are_translated_without_leaking_the_key(self):
        with mock.patch(HTTP, side_effect=router({"geocode/json": FakeResponse(200, {"status": "REQUEST_DENIED", "error_message": SECRET})})):
            with self.assertRaises(ProviderError) as ctx:
                geocoding.geocode("Salvador")
        self.assertNotIn(SECRET, str(ctx.exception))
        with mock.patch(HTTP, side_effect=router({"geocode/json": FakeResponse(200, {"status": "OVER_QUERY_LIMIT"})})):
            with self.assertRaises(TemporaryProviderError):
                geocoding.geocode("Recife")

    @override_settings(GEOCODING_PROVIDER="nominatim", OSM_CONTACT="contato@example.com")
    def test_provider_can_be_forced_to_nominatim(self):
        self.assertEqual(geocoding.provider_name(), "nominatim")
        nominatim = [{"display_name": "Salvador, Bahia, Brasil", "lat": "-12.97", "lon": "-38.50"}]
        with mock.patch(HTTP, side_effect=router({"nominatim": FakeResponse(200, nominatim)})):
            self.assertEqual(geocoding.geocode("Salvador").name, "Salvador")

    @override_settings(GOOGLE_MAPS_API_KEY="")
    def test_without_google_key_falls_back_to_nominatim_and_needs_contact(self):
        self.assertEqual(geocoding.provider_name(), "nominatim")
        with self.assertRaises(ProviderError):
            geocoding.geocode("Salvador")
