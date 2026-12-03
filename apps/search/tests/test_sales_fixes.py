"""Voos para o grupo, compra do voo escolhido, ônibus informado pelo usuário e demonstração oculta."""

from datetime import date, timedelta
from unittest import mock

from django.core.cache import cache
from django.test import override_settings

from apps.search.models import Offer, SearchJob
from apps.search.providers import registry
from apps.search.providers.base import SearchQuery
from apps.search.providers.flights.serpapi import SerpApiFlightProvider
from common.testing import APITestBase, make_trip, make_user

BOOKING = {"booking_options": [
    {"together": {"book_with": "Azul", "airline": True, "price": 1598,
                  "booking_request": {"url": "https://www.google.com/travel/clk/f", "post_data": "u=abc"}}},
    {"together": {"book_with": "Falso", "booking_request": {"url": "https://evil.example/x", "post_data": "u=abc"}}},
]}


def flights_payload(price=1598):
    return {"best_flights": [{"price": price, "booking_token": "TOKEN", "total_duration": 120, "flights": [
        {"airline": "Azul", "flight_number": "AD 1", "departure_airport": {"id": "GRU", "time": "2027-01-12 10:00"},
         "arrival_airport": {"id": "SSA", "time": "2027-01-12 12:00"}}]}]}


@override_settings(SERPAPI_API_KEY="k", PROVIDER_DAILY_LIMITS={})
class FlightGroupTests(APITestBase):
    def query(self, travelers):
        return SearchQuery("São Paulo", "Salvador", date(2027, 1, 12), date(2027, 1, 15), travelers)

    def search(self, travelers):
        provider = SerpApiFlightProvider()
        with mock.patch.object(provider, "get_json", return_value=flights_payload()) as call:
            offers = provider.search(self.query(travelers), {"transport"}, 5)
        return offers[0], call.call_args.kwargs["params"]

    def test_price_is_for_the_whole_group(self):
        offer, params = self.search(3)
        self.assertEqual((params["adults"], offer.price_unit, offer.extra["passengers"]), (3, "per_group", 3))
        self.assertEqual(offer.extra["booking"]["token"], "TOKEN")

    def test_single_traveler_and_large_group_are_per_person(self):
        self.assertEqual(self.search(1)[0].price_unit, "per_person")
        offer, params = self.search(12)
        self.assertEqual((params["adults"], offer.price_unit), (1, "per_person"))


class DemoHidingTests(APITestBase):
    def names(self):
        registry.clear_cache()
        return {p.name for p in registry.get_providers()}

    @override_settings(SEARCH_PROVIDERS=["serpapi_flights", "demo_buses"], SERPAPI_API_KEY="k", HIDE_DEMO_WHEN_REAL=["bus"])
    def test_demo_bus_is_hidden_with_real_data(self):
        self.assertEqual(self.names(), {"serpapi_flights"})

    @override_settings(SEARCH_PROVIDERS=["serpapi_flights", "demo_buses"], SERPAPI_API_KEY="", HIDE_DEMO_WHEN_REAL=["bus"])
    def test_pure_demo_mode_keeps_buses(self):
        self.assertEqual(self.names(), {"demo_buses"})


@override_settings(SERPAPI_API_KEY="k", PROVIDER_DAILY_LIMITS={}, SEARCH_PROVIDERS=["serpapi_flights"])
class BookingAndManualTests(APITestBase):
    def setUp(self):
        super().setUp()
        cache.clear()
        registry.clear_cache()
        self.user = make_user()
        self.trip = make_trip(self.user, travelers=3)
        self.login(self.user)

    def flight(self):
        return Offer.objects.create(
            trip=self.trip, category="transport", kind="flight", direction="outbound", data_kind="real",
            provider="serpapi_flights", provider_label="Google Flights", title="Azul", price=1598,
            price_unit="per_group", retrieved_at=self.trip.created_at,
            extra={"passengers": 3, "booking": {"token": "TOKEN", "params": {"adults": 3}}},
        )

    def test_booking_options_and_signed_redirect(self):
        offer = self.flight()
        with mock.patch.object(SerpApiFlightProvider, "get_json", return_value=BOOKING) as call:
            first = self.client.post(f"/api/v1/offers/{offer.pk}/flight-options/")
            self.client.post(f"/api/v1/offers/{offer.pk}/flight-options/")
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(call.call_count, 1)  # a segunda consulta vem do cache
        self.assertEqual([o["seller"] for o in first.data["options"]], ["Azul"])
        self.client.logout()
        url = first.data["options"][0]["url"]
        page = self.client.get(url)
        self.assertContains(page, 'action="https://www.google.com/travel/clk/f"')
        self.assertContains(page, 'name="u" value="abc"')
        self.assertEqual(self.client.get(url + "x").status_code, 410)

    def test_other_user_cannot_consult_options(self):
        offer = self.flight()
        self.login(make_user("outro"))
        self.assertEqual(self.client.post(f"/api/v1/offers/{offer.pk}/flight-options/").status_code, 404)

    def test_manual_bus_appears_in_any_search_and_can_be_deleted(self):
        body = {"direction": "outbound", "company": "Viação X", "price": "120.00"}
        created = self.client.post(f"/api/v1/trips/{self.trip.pk}/bus-offers/", body, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        self.assertTrue(created.data["is_manual"])
        job = SearchJob.objects.create(trip=self.trip, categories=["transport"])
        results = self.client.get(f"/api/v1/search/{job.pk}/offers/?category=transport").data["results"]
        self.assertEqual((results[0]["title"], results[0]["estimated_total"]), ("Viação X", "360.00"))
        self.assertEqual(self.client.delete(f"/api/v1/offers/{created.data['id']}/").status_code, 204)

    def test_manual_bus_rejects_bad_input_and_foreign_trip(self):
        body = {"direction": "outbound", "company": "X", "price": "-1", "booking_url": "javascript:alert(1)"}
        self.assertEqual(self.client.post(f"/api/v1/trips/{self.trip.pk}/bus-offers/", body, format="json").status_code, 400)
        self.login(make_user("outro"))
        body = {"direction": "outbound", "company": "X", "price": "1"}
        self.assertEqual(self.client.post(f"/api/v1/trips/{self.trip.pk}/bus-offers/", body, format="json").status_code, 404)


@override_settings(LIST_PAID_PHOTOS=2)
class DeferredPhotoTests(APITestBase):
    def test_only_the_first_paid_photos_load_in_lists(self):
        from apps.search.services.photos import mark_deferred

        paid = [Offer(provider="google_places_restaurants", extra={"photos": [{"source": "google_places", "ref": f"r{i}"}]}) for i in range(4)]
        free = Offer(provider="serpapi_hotels", extra={"photos": [{"source": "url", "url": "https://x.test/a.jpg"}]})
        offers = [paid[0], free, *paid[1:]]
        mark_deferred(offers)
        self.assertEqual([o.defer_image for o in offers], [False, False, False, True, True])
