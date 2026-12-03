"""Integrações reais: todas as chamadas HTTP são simuladas (nenhum teste acessa a internet)."""

from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest import mock

import requests
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.search.models import Offer, ProviderCall
from apps.search.providers.base import ProviderError, TemporaryProviderError
from apps.search.providers.osm_base import OsmProvider
from apps.search.providers.registry import get_providers
from apps.search.services import http, routing
from common.testing import APITestBase, make_trip, make_user

HTTP = "apps.search.services.http.requests.request"
SECRET = "chave-super-secreta-123"


class FakeResponse:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code = status
        self._payload = payload
        self.headers = headers or {}

    def json(self):
        if self._payload is None:
            raise ValueError("sem json")
        return self._payload


def router(routes, calls=None):
    """Devolve um substituto de requests.request que responde por trecho da URL."""

    def fake(method, url, **kwargs):
        if calls is not None:
            calls.append((method, url, kwargs))
        for fragment, response in routes.items():
            if fragment in url:
                return response(kwargs) if callable(response) else response
        raise AssertionError(f"chamada inesperada: {url}")

    return fake


NOMINATIM = FakeResponse(payload=[{"display_name": "Salvador, Bahia, Brasil", "lat": "-12.97", "lon": "-38.51"}])
OVERPASS_RESTAURANTS = FakeResponse(payload={"elements": [
    {"type": "node", "id": 1, "lat": -12.97, "lon": -38.5, "tags": {
        "name": "Moqueca da Bahia", "amenity": "restaurant", "cuisine": "seafood;brazilian",
        "website": "https://moqueca.example", "wikimedia_commons": "File:Moqueca prato.jpg", "opening_hours": "Mo-Su 11:00-23:00"}},
    {"type": "node", "id": 2, "lat": -12.96, "lon": -38.49, "tags": {"name": "Lanchonete Simples", "amenity": "fast_food"}},
    {"type": "node", "id": 3, "lat": -12.95, "lon": -38.48, "tags": {"amenity": "restaurant"}},  # sem nome: ignorado
]})
OVERPASS_ATTRACTIONS = FakeResponse(payload={"elements": [
    {"type": "way", "id": 9, "center": {"lat": -12.97, "lon": -38.51}, "tags": {"name": "Museu de Arte", "tourism": "museum", "fee": "no", "wikidata": "Q1"}},
    {"type": "node", "id": 10, "lat": -12.98, "lon": -38.52, "tags": {"name": "Mirante do Farol", "tourism": "viewpoint"}},
]})
OVERPASS_LODGING = FakeResponse(payload={"elements": [
    {"type": "node", "id": 20, "lat": -12.97, "lon": -38.5, "tags": {"name": "Pousada Mar", "tourism": "guest_house"}},
    {"type": "node", "id": 21, "lat": -12.97, "lon": -38.5, "tags": {"name": "Hotel Centro", "tourism": "hotel"}},
]})


class ProviderTestBase(APITestBase):
    def setUp(self):
        super().setUp()
        self.user = make_user()
        self.trip = make_trip(self.user, origin="São Paulo", destination="Salvador")
        patcher = mock.patch.object(OsmProvider, "min_interval", 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def offers(self, job, category):
        return list(job.offers.filter(category=category))


@override_settings(SEARCH_PROVIDER_MAX_ATTEMPTS=3, SEARCH_PROVIDER_BACKOFF_SECONDS=0, PROVIDER_DAILY_LIMITS={})
class HttpClientTests(APITestBase):
    def test_retries_rate_limit_then_succeeds_and_logs_each_call(self):
        responses = iter([FakeResponse(429, headers={"Retry-After": "0"}), FakeResponse(payload={"ok": True})])
        with mock.patch(HTTP, side_effect=lambda *a, **k: next(responses)), mock.patch("apps.search.services.http.time.sleep"):
            data = http.request_json("acme", "buscar", "GET", "https://api.example/x", headers={"X-Key": SECRET})
        self.assertEqual(data, {"ok": True})
        self.assertEqual(list(ProviderCall.objects.order_by("id").values_list("status_code", "ok")), [(429, False), (200, True)])

    def test_auth_error_does_not_leak_credentials(self):
        with mock.patch(HTTP, return_value=FakeResponse(403)):
            with self.assertRaises(ProviderError) as ctx:
                http.request_json("acme", "buscar", "GET", "https://api.example/x", params={"key": SECRET}, headers={"X-Key": SECRET})
        self.assertNotIn(SECRET, str(ctx.exception))
        for call in ProviderCall.objects.all():
            self.assertNotIn(SECRET, f"{call.provider}{call.operation}{call.error}")

    def test_timeouts_are_temporary_after_limited_attempts(self):
        with mock.patch(HTTP, side_effect=requests.Timeout("lento")) as fake, mock.patch("apps.search.services.http.time.sleep"):
            with self.assertRaises(TemporaryProviderError):
                http.request_json("acme", "buscar", "GET", "https://api.example/x")
        self.assertEqual(fake.call_count, 3)

    @override_settings(PROVIDER_DAILY_LIMITS={"acme": 2})
    def test_daily_quota_blocks_further_calls(self):
        with mock.patch(HTTP, return_value=FakeResponse(payload={})) as fake:
            http.request_json("acme", "a", "GET", "https://api.example/x")
            http.request_json("acme", "b", "GET", "https://api.example/x")
            with self.assertRaises(ProviderError):
                http.request_json("acme", "c", "GET", "https://api.example/x")
        self.assertEqual(fake.call_count, 2)

    def test_invalid_json_is_a_provider_error(self):
        with mock.patch(HTTP, return_value=FakeResponse(200, payload=None)):
            with self.assertRaises(ProviderError):
                http.request_json("acme", "a", "GET", "https://api.example/x")


class RegistryTests(APITestBase):
    @override_settings(SEARCH_PROVIDERS=["osm_restaurants", "demo_restaurants", "demo_flights"], OSM_CONTACT="")
    def test_unconfigured_real_provider_is_skipped_and_demo_stays(self):
        self.assertEqual([p.name for p in get_providers()], ["demo_restaurants", "demo_flights"])

    @override_settings(SEARCH_PROVIDERS=["osm_restaurants", "demo_restaurants", "demo_flights"], OSM_CONTACT="contato@example.com")
    def test_active_real_provider_replaces_demo_only_for_its_service(self):
        self.assertEqual([p.name for p in get_providers()], ["osm_restaurants", "demo_flights"])

    @override_settings(SEARCH_PROVIDERS=["google_places_restaurants", "osm_restaurants"], GOOGLE_MAPS_API_KEY="", OSM_CONTACT="x@example.com")
    def test_each_provider_can_be_enabled_or_disabled_individually(self):
        self.assertEqual([p.name for p in get_providers()], ["osm_restaurants"])

    @override_settings(SEARCH_PROVIDERS=["booking_accommodations", "demo_accommodations"], BOOKING_API_KEY="", BOOKING_AFFILIATE_ID="")
    def test_pending_provider_without_credentials_never_hides_demo(self):
        self.assertEqual([p.name for p in get_providers()], ["demo_accommodations"])


@override_settings(
    SEARCH_PROVIDERS=["osm_restaurants", "osm_attractions", "osm_accommodations"], OSM_CONTACT="contato@example.com",
    PROVIDER_DAILY_LIMITS={}, GEOCODING_PROVIDER="nominatim",
)
class OsmTests(ProviderTestBase):
    ROUTES = {
        "commons.wikimedia.org": FakeResponse(payload={"query": {"pages": []}}),
        "nominatim": NOMINATIM,
        "overpass": lambda kw: (
            OVERPASS_RESTAURANTS if "amenity" in kw["data"]["data"]
            else OVERPASS_ATTRACTIONS if "museum" in kw["data"]["data"] else OVERPASS_LODGING
        ),
    }

    def run_osm(self, calls=None):
        with mock.patch(HTTP, side_effect=router(self.ROUTES, calls)):
            return self.run_search(self.trip)

    def test_real_places_are_normalized_without_inventing_prices_or_ratings(self):
        job = self.run_osm()
        self.assertEqual(job.status, "completed")
        restaurants = {o.title: o for o in self.offers(job, "restaurant")}
        self.assertEqual(set(restaurants), {"Moqueca da Bahia", "Lanchonete Simples"})  # sem nome é ignorado
        moqueca = restaurants["Moqueca da Bahia"]
        self.assertEqual(moqueca.data_kind, "real")
        self.assertIsNone(moqueca.price)
        self.assertIsNone(moqueca.rating)
        self.assertEqual(moqueca.cuisine, "Seafood")
        self.assertEqual(moqueca.booking_url, "https://moqueca.example")
        self.assertIn("OpenStreetMap", moqueca.provider_label)
        self.assertTrue(moqueca.image_url.startswith("https://commons.wikimedia.org/wiki/Special:FilePath/Moqueca_prato.jpg"))
        self.assertEqual(moqueca.extra["photos"][0]["credit"], "Wikimedia Commons")
        self.assertEqual(restaurants["Lanchonete Simples"].image_url, "")

    def test_free_attraction_has_zero_price_only_when_source_says_so(self):
        offers = {o.title: o for o in self.offers(self.run_osm(), "attraction")}
        self.assertEqual(offers["Museu de Arte"].price, Decimal("0.00"))
        self.assertIsNone(offers["Mirante do Farol"].price)
        self.assertEqual(offers["Museu de Arte"].latitude, Decimal("-12.970000"))  # coordenadas de "way" (center)

    def test_accommodation_kinds_and_preference_filter(self):
        kinds = {o.title: o.kind for o in self.offers(self.run_osm(), "accommodation")}
        self.assertEqual(kinds, {"Pousada Mar": "pousada", "Hotel Centro": "hotel"})
        self.trip.accommodation_type = "pousada"
        self.trip.save()
        self.assertEqual([o.title for o in self.offers(self.run_search(self.trip, ["accommodation"]), "accommodation")], [])

    def test_geocoding_is_cached_and_provider_results_are_reused(self):
        calls = []
        self.run_osm(calls)
        first = len(calls)
        self.assertEqual(sum("nominatim" in url for _, url, _ in calls), 1)  # um só geocode para 3 provedores
        self.run_osm(calls)
        self.assertEqual(len(calls), first)  # segunda pesquisa igual: tudo vem do cache

    def test_sends_identifying_user_agent_and_never_the_trip_owner(self):
        calls = []
        self.run_osm(calls)
        for _, _, kwargs in calls:
            self.assertEqual(kwargs["headers"]["User-Agent"], "TripRoteiro/1.0 (contato@example.com)")
            self.assertNotIn(self.user.email, str(kwargs))

    def test_unknown_destination_is_reported_as_provider_error(self):
        routes = {**self.ROUTES, "nominatim": FakeResponse(payload=[])}
        with mock.patch(HTTP, side_effect=router(routes)):
            job = self.run_search(self.trip)
        self.assertEqual(job.status, "failed")
        self.assertIn("não encontrado", job.provider_results[0]["message"])


@override_settings(SEARCH_PROVIDERS=["google_places_restaurants", "google_places_attractions", "google_places_accommodations"],
                   GOOGLE_MAPS_API_KEY=SECRET, GOOGLE_PLACES_TIER="enterprise", PROVIDER_DAILY_LIMITS={})
class GooglePlacesTests(ProviderTestBase):
    PLACE = {
        "id": "ChIJabc", "displayName": {"text": "Cantina Bella"}, "formattedAddress": "Rua A, 10 - Salvador",
        "location": {"latitude": -12.97, "longitude": -38.5}, "rating": 4.6, "userRatingCount": 812,
        "priceRange": {"startPrice": {"currencyCode": "BRL", "units": "40"}, "endPrice": {"currencyCode": "BRL", "units": "80"}},
        "primaryTypeDisplayName": {"text": "Restaurante italiano"}, "googleMapsUri": "https://maps.google.com/?cid=1",
        "websiteUri": "https://bella.example", "types": ["restaurant"],
        "photos": [{"name": "places/ChIJabc/photos/AbC_123", "authorAttributions": [{"displayName": "Maria", "uri": "https://maps.google.com/u/1"}]}],
        "regularOpeningHours": {"periods": [{"open": {"day": 0, "hour": 12, "minute": 0}, "close": {"day": 0, "hour": 23, "minute": 30}}]},
    }

    def run_google(self, calls=None, place=None, categories=None):
        routes = {"places:searchText": FakeResponse(payload={"places": [place or self.PLACE]})}
        with mock.patch(HTTP, side_effect=router(routes, calls)):
            return self.run_search(self.trip, categories or ["restaurant"])

    def test_restaurant_is_normalized_with_price_range_as_estimate(self):
        offer = self.offers(self.run_google(), "restaurant")[0]
        self.assertEqual((offer.title, offer.rating, offer.rating_count), ("Cantina Bella", Decimal("4.60"), 812))
        self.assertEqual((offer.price, offer.data_kind), (Decimal("60.00"), "estimate"))  # ponto médio da faixa do Google
        self.assertIn("40 a 80", offer.price_note)
        self.assertEqual(offer.external_id, "ChIJabc")
        self.assertEqual(offer.cuisine, "Restaurante italiano")
        self.assertEqual((offer.opens_at.hour, offer.closes_at.hour), (12, 23))  # 10/01/2027 é domingo
        self.assertEqual(offer.image_url, "")  # a foto nunca é guardada: só a referência
        self.assertEqual(offer.extra["photos"][0]["credit"], "Maria")

    def test_api_key_and_field_mask_follow_tier_and_key_stays_out_of_results(self):
        calls = []
        self.run_google(calls)
        _, url, kwargs = calls[0]
        self.assertEqual(kwargs["headers"]["X-Goog-Api-Key"], SECRET)
        self.assertIn("places.rating", kwargs["headers"]["X-Goog-FieldMask"])
        self.assertNotIn(SECRET, url)
        self.assertEqual(kwargs["json"]["textQuery"], "restaurantes em Salvador")
        with override_settings(GOOGLE_PLACES_TIER="pro"):
            calls.clear()
            self.run_google(calls)
        self.assertNotIn("places.rating", calls[0][2]["headers"]["X-Goog-FieldMask"])

    def test_google_content_is_never_cached(self):
        calls = []
        self.run_google(calls)
        self.run_google(calls)
        self.assertEqual(len(calls), 2)

    def test_api_exposes_signed_photo_link_without_the_key(self):
        job = self.run_google()
        self.login(self.user)
        data = self.client.get(reverse("search-offers", args=[job.pk]), {"category": "restaurant"}).json()["results"][0]
        self.assertIn(f"/api/v1/offers/{data['id']}/photo/?t=", data["image_url"])
        self.assertNotIn(SECRET, data["image_url"])
        self.assertEqual((data["image_credit"], data["is_affiliate"]), ("Maria", False))

    def test_photo_endpoint_redirects_with_valid_signature_only(self):
        offer = self.offers(self.run_google(), "restaurant")[0]
        self.login(self.user)
        link = self.client.get(reverse("search-offers", args=[offer.search_job_id]), {"category": "restaurant"}).json()["results"][0]["image_url"]
        self.client.force_authenticate(None)
        media = {"/media": FakeResponse(payload={"photoUri": "https://lh3.googleusercontent.com/p/abc"})}
        with mock.patch(HTTP, side_effect=router(media)) as fake:
            ok = self.client.get(link.split("testserver")[1] + "&w=500")
            self.assertEqual((ok.status_code, ok["Location"]), (302, "https://lh3.googleusercontent.com/p/abc"))
            self.assertEqual(fake.call_args.kwargs["params"]["maxWidthPx"], 640)  # largura limitada às permitidas
            self.assertEqual(self.client.get(reverse("offer-photo", args=[offer.pk])).status_code, 404)  # sem assinatura
            self.assertEqual(self.client.get(reverse("offer-photo", args=[offer.pk]) + "?t=forjado").status_code, 404)
            self.assertEqual(fake.call_count, 1)

    def test_photo_endpoint_refuses_unexpected_hosts(self):
        offer = self.offers(self.run_google(), "restaurant")[0]
        self.login(self.user)
        link = self.client.get(reverse("search-offers", args=[offer.search_job_id]), {"category": "restaurant"}).json()["results"][0]["image_url"]
        evil = {"/media": FakeResponse(payload={"photoUri": "https://evil.example/x.jpg"})}
        with mock.patch(HTTP, side_effect=router(evil)):
            self.assertEqual(self.client.get(link.split("testserver")[1]).status_code, 404)

    def test_accommodation_has_no_invented_price(self):
        place = {**self.PLACE, "types": ["bed_and_breakfast", "lodging"], "priceRange": None}
        offer = self.offers(self.run_google(place=place, categories=["accommodation"]), "accommodation")[0]
        self.assertEqual((offer.kind, offer.price, offer.price_unit), ("pousada", None, "per_night"))

    def test_attraction_tags_map_to_trip_interests(self):
        place = {**self.PLACE, "types": ["museum", "tourist_attraction"], "priceRange": None}
        offer = self.offers(self.run_google(place=place, categories=["attraction"]), "attraction")[0]
        self.assertEqual((offer.tags, offer.price), (["culture"], None))


@override_settings(
    SEARCH_PROVIDERS=["serpapi_hotels", "google_places_accommodations", "nominatim_accommodations", "demo_accommodations"],
    SERPAPI_API_KEY="test-key", GOOGLE_MAPS_API_KEY=SECRET, OSM_CONTACT="a@b.test", PROVIDER_DAILY_LIMITS={},
)
class SerpApiHotelTests(ProviderTestBase):
    PAYLOAD = {"properties": [
        {"type": "hotel", "name": "Hotel Mar", "property_token": "tok1", "link": "https://hotelmar.example/",
         "gps_coordinates": {"latitude": -12.97, "longitude": -38.51}, "overall_rating": 4.5, "reviews": 320,
         "extracted_hotel_class": 4, "amenities": ["Wi-Fi", "Piscina"],
         "rate_per_night": {"extracted_lowest": 300}, "total_rate": {"extracted_lowest": 900},
         "images": [{"thumbnail": "https://lh3.googleusercontent.com/t1", "original_image": "https://lh3.googleusercontent.com/o1"},
                    {"thumbnail": "http://inseguro.example/x.jpg"}],
         "prices": [{"source": "Booking.com", "rate_per_night": {"extracted_lowest": 310}},
                    {"source": "Expedia.com", "rate_per_night": {"extracted_lowest": 300}, "free_cancellation": True},
                    {"source": "Sem preço"}]},
        {"type": "hotel", "name": "Hostel Barra", "rate_per_night": {"extracted_lowest": 90}},
        {"type": "hotel", "name": "Hotel Sem Preço", "overall_rating": 4.0},
        {"type": "hotel", "name": "Hotel Mar"},  # duplicado: ignorado
        {"type": "hotel"},  # sem nome: ignorado
    ], "ads": [{"name": "Anúncio pago", "extracted_price": 1}]}

    def run_hotels(self, calls=None, payload=None):
        with mock.patch(HTTP, side_effect=router({"search.json": FakeResponse(payload=payload or self.PAYLOAD)}, calls)):
            return self.run_search(self.trip, ["accommodation"])

    def test_search_uses_trip_dates_and_guests_and_keeps_stay_prices_and_source_deals(self):
        calls = []
        job = self.run_hotels(calls)
        params = calls[0][2]["params"]
        self.assertEqual((params["engine"], params["check_in_date"], params["check_out_date"], params["adults"], params["currency"]),
                         ("google_hotels", "2027-01-10", "2027-01-13", 2, "BRL"))
        self.assertEqual(len(calls), 1)  # só o Google Hotels: Google Places e Nominatim saem de cena
        offers = {o.title: o for o in job.offers.filter(category="accommodation")}
        self.assertEqual(sorted(offers), ["Hostel Barra", "Hotel Mar", "Hotel Sem Preço"])
        mar = offers["Hotel Mar"]
        self.assertEqual((mar.data_kind, mar.price, mar.price_unit, mar.kind, mar.rating, mar.rating_count),
                         ("real", Decimal("300"), "per_night", "hotel", Decimal("4.5"), 320))
        self.assertEqual((mar.latitude, mar.longitude), (Decimal("-12.970000"), Decimal("-38.510000")))
        self.assertEqual([d["source"] for d in mar.extra["deals"]], ["Expedia.com", "Booking.com"])
        self.assertEqual((mar.extra["stay_total"], mar.extra["amenities"]), ("900", ["Wi-Fi", "Piscina"]))
        self.assertEqual([p["url"] for p in mar.extra["photos"]], ["https://lh3.googleusercontent.com/o1"])
        self.assertEqual(offers["Hostel Barra"].kind, "hostel")
        self.assertIsNone(offers["Hotel Sem Preço"].price)  # preço desconhecido nunca vira zero
        self.assertFalse(job.offers.filter(provider="demo_accommodations").exists())

    def test_api_exposes_deals_amenities_and_highlights_cheapest(self):
        job = self.run_hotels()
        self.login(self.user)
        data = self.client.get(reverse("search-offers", args=[job.pk]), {"category": "accommodation"}).json()
        mar = next(o for o in data["results"] if o["title"] == "Hotel Mar")
        hostel = next(o for o in data["results"] if o["title"] == "Hostel Barra")
        self.assertEqual((mar["stay_total"], mar["amenities"]), ("900", ["Wi-Fi", "Piscina"]))
        self.assertIn("cheapest", hostel["highlights"])
        self.assertIn("best_value", mar["highlights"])  # única com nota >= 4,0 e preço

    def test_error_response_fails_without_fake_results(self):
        job = self.run_hotels(payload={"error": "Google Hotels hasn't returned any results"})
        self.assertEqual(job.status, "failed")

    @override_settings(SERPAPI_API_KEY="", SEARCH_PROVIDERS=["serpapi_hotels", "google_places_accommodations"])
    def test_without_serpapi_key_google_places_still_serves_accommodations(self):
        self.assertEqual([p.name for p in get_providers()], ["google_places_accommodations"])


@override_settings(SEARCH_PROVIDERS=["serpapi_flights", "demo_flights"], SERPAPI_API_KEY="test-key", PROVIDER_DAILY_LIMITS={})
class SerpApiTests(ProviderTestBase):
    @staticmethod
    def offer(airline, amount, stops=0):
        flight = {"airline": airline, "departure_airport": {"time": "2027-01-10 08:00", "id": "GRU"},
                  "arrival_airport": {"time": "2027-01-10 10:30", "id": "CNF"}}
        return {"price": amount, "total_duration": 150, "flights": [flight] * (stops + 1)}

    def run_flights(self, calls=None):
        payload = {"best_flights": [self.offer("GOL", 640)], "other_flights": [self.offer("LATAM", 900, 1), self.offer("Azul", 1000)],
                   "search_metadata": {"google_flights_url": "https://www.google.com/travel/flights?test=1"}}
        with mock.patch(HTTP, side_effect=router({"search.json": FakeResponse(payload=payload)}, calls)):
            return self.run_search(self.trip, ["transport"])

    def test_search_compares_airlines_and_prices_the_whole_group(self):
        calls = []
        job = self.run_flights(calls)
        offers = list(job.offers.filter(direction="outbound").order_by("price"))
        self.assertEqual([o.provider for o in offers], ["serpapi_flights"] * 3)
        self.assertEqual([o.title.split(" (")[0] for o in offers], ["GOL", "LATAM", "Azul"])
        self.assertEqual((offers[0].data_kind, offers[0].price, offers[0].price_unit, offers[0].duration_minutes),
                         ("real", Decimal("640"), "per_group", 150))
        self.assertIn("google.com/travel/flights", offers[0].booking_url)
        self.assertFalse(job.offers.filter(provider="demo_flights").exists())
        params = calls[0][2]["params"]
        self.assertEqual((params["adults"], params["departure_id"], params["type"]), (self.trip.travelers, "GRU,CGH", 2))
        self.assertNotIn("include_airlines", params)
        self.assertEqual(len(calls), 2)  # ida e volta

    def test_duplicates_are_removed_and_flight_details_are_kept(self):
        gol = self.offer("GOL", 640)
        gol["flights"][0]["flight_number"] = "G3 1234"
        payload = {"best_flights": [gol], "other_flights": [gol, self.offer("Azul", 700)],
                   "price_insights": {"price_level": "low"}}
        with mock.patch(HTTP, return_value=FakeResponse(payload=payload)):
            job = self.run_search(self.trip, ["transport"])
        offers = list(job.offers.filter(direction="outbound").order_by("price"))
        self.assertEqual(len(offers), 2)
        self.assertEqual((offers[0].extra["flight_numbers"], offers[0].extra["price_level"]), (["G3 1234"], "low"))

    def test_compare_filters_sort_and_highlight_flights(self):
        # direto R$ 700/150min x 1 escala R$ 600/400min x direto caro e rápido R$ 900/100min
        payload = {"best_flights": [self.offer("GOL", 700), self.offer("LATAM", 600, 1)],
                   "other_flights": [self.offer("Azul", 900)]}
        payload["best_flights"][1]["total_duration"] = 400
        payload["other_flights"][0]["total_duration"] = 100
        with mock.patch(HTTP, return_value=FakeResponse(payload=payload)):
            job = self.run_search(self.trip, ["transport"])
        self.login(self.user)
        url = reverse("search-offers", args=[job.pk])
        base = {"category": "transport", "direction": "outbound"}
        data = self.client.get(url, {**base, "sort": "price"}).json()["results"]
        marks = {o["airlines"][0]: o["highlights"] for o in data}
        self.assertIn("cheapest", marks["LATAM"])
        self.assertIn("fastest", marks["Azul"])
        self.assertIn("best_value", marks["GOL"])  # 700 + 75 = 775 < 600+200+60 = 860 < 900+50 = 950
        direct = self.client.get(url, {**base, "max_stops": 0}).json()["results"]
        self.assertEqual(sorted(o["airlines"][0] for o in direct), ["Azul", "GOL"])
        self.assertEqual([o["stops"] for o in direct], [0, 0])
        quick = self.client.get(url, {**base, "max_duration": 200}).json()["results"]
        self.assertEqual(len(quick), 2)
        named = self.client.get(url, {**base, "airline": "latam"}).json()["results"]
        self.assertEqual([o["airlines"] for o in named], [["LATAM"]])
        by_stops = self.client.get(url, {**base, "sort": "stops"}).json()["results"]
        self.assertEqual(by_stops[-1]["stops"], 1)

    def test_error_response_fails_instead_of_fake_empty_results(self):
        with mock.patch(HTTP, return_value=FakeResponse(payload={"error": "erro"})):
            job = self.run_search(self.trip, ["transport"])
        self.assertEqual(job.status, "failed")

    def test_airline_logos_from_flight_segments_and_offer_reach_api(self):
        first = self.offer("GOL", 640)
        first["flights"][0]["airline_logo"] = "https://www.gstatic.com/flights/airline_logos/70px/G3.png"
        first["flights"].append({**first["flights"][0], "airline": "Azul",
                                 "airline_logo": "https://www.gstatic.com/flights/airline_logos/70px/AD.png"})
        first["airline_logo"] = "https://www.gstatic.com/flights/airline_logos/70px/multi.png"
        second = self.offer("LATAM", 900)
        second["airline_logo"] = "https://www.gstatic.com/flights/airline_logos/70px/LA.png"
        with mock.patch(HTTP, return_value=FakeResponse(payload={"best_flights": [first, second]})):
            job = self.run_search(self.trip, ["transport"])
        self.login(self.user)
        response = self.client.get(reverse("search-offers", args=[job.pk]), {"category": "transport"}).json()
        items = {offer["title"]: offer for offer in response["results"]}
        mixed = next(offer for title, offer in items.items() if title.startswith("GOL"))
        single = next(offer for title, offer in items.items() if title.startswith("LATAM"))
        self.assertEqual([p["url"] for p in mixed["images"]], [
            "https://www.gstatic.com/flights/airline_logos/70px/G3.png",
            "https://www.gstatic.com/flights/airline_logos/70px/AD.png",
        ])
        self.assertEqual(single["image_url"], second["airline_logo"])

    def test_invalid_airline_logo_is_ignored(self):
        from apps.search.providers.flights.serpapi import airline_logos

        self.assertEqual(airline_logos({"airline_logo": "javascript:alert(1)"}, [
            {"airline_logo": "http://example.com/logo.png"}, {"airline_logo": None},
        ]), [])

    def test_flight_times_use_airport_time_zone(self):
        from apps.search.providers.flights.serpapi import aware

        self.assertEqual(aware("2027-01-10 08:00", "MAO").utcoffset().total_seconds(), -4 * 3600)
        self.assertEqual(aware("2027-01-10 08:00", "GRU").utcoffset().total_seconds(), -3 * 3600)
        self.assertIsNone(aware("2027-01-10 08:00", "ZZZ"))

    def test_city_without_airport_is_reported_not_guessed(self):
        self.trip.destination = "Cidade Inexistente"
        self.trip.save()
        job = self.run_search(self.trip, ["transport"])
        self.assertEqual(job.status, "failed")
        self.assertIn("sem aeroporto", job.provider_results[0]["message"])

    def test_bus_preference_skips_flights(self):
        self.trip.transport_preference = "bus"
        self.trip.save()
        with mock.patch(HTTP, side_effect=AssertionError("não deve chamar")):
            job = self.run_search(self.trip, ["transport"])
        self.assertEqual(job.provider_results[0]["status"], "skipped")


@override_settings(SEARCH_PROVIDERS=["busbud_buses", "demo_buses"], BUSBUD_TOKEN="tok", PROVIDER_DAILY_LIMITS={})
class PendingProviderTests(ProviderTestBase):
    def test_configured_pending_provider_fails_clearly_without_network_calls(self):
        with mock.patch(HTTP, side_effect=AssertionError("não deve chamar a rede")):
            job = self.run_search(self.trip, ["transport"])
        self.assertEqual((job.status, job.provider_results[0]["provider"]), ("failed", "busbud_buses"))
        self.assertIn("aguardando", job.provider_results[0]["message"])
        self.assertEqual(ProviderCall.objects.count(), 0)


class RoutingTests(APITestBase):
    A, B = (-12.97, -38.51), (-13.00, -38.50)

    @override_settings(ROUTING_PROVIDERS=["google_routes", "osrm"], GOOGLE_MAPS_API_KEY="", OSRM_URL="")
    def test_without_providers_falls_back_to_flagged_estimate(self):
        route = routing.get_route(self.A, self.B)
        self.assertTrue(route.estimated)
        self.assertEqual(route.provider, "estimate")
        self.assertGreater(route.distance_m, 3000)

    @override_settings(ROUTING_PROVIDERS=["osrm"], OSRM_URL="https://osrm.example", PROVIDER_DAILY_LIMITS={})
    def test_osrm_route_is_real_and_cached(self):
        calls = []
        osrm = {"/route/v1/driving/": FakeResponse(payload={"routes": [{"distance": 4210.5, "duration": 612.2}]})}
        with mock.patch(HTTP, side_effect=router(osrm, calls)):
            first, second = routing.get_route(self.A, self.B), routing.get_route(self.A, self.B)
        self.assertEqual((first.distance_m, first.duration_s, first.estimated), (4210, 612, False))
        self.assertEqual(second.provider, "osrm")
        self.assertEqual(len(calls), 1)
        self.assertIn("-38.51,-12.97;-38.5,-13.0", calls[0][1])  # OSRM usa lon,lat

    @override_settings(ROUTING_PROVIDERS=["google_routes", "osrm"], GOOGLE_MAPS_API_KEY=SECRET, OSRM_URL="https://osrm.example",
                       PROVIDER_DAILY_LIMITS={}, SEARCH_PROVIDER_BACKOFF_SECONDS=0)
    def test_falls_through_to_next_provider_when_one_fails(self):
        routes = {"routes.googleapis.com": FakeResponse(403), "osrm.example": FakeResponse(payload={"routes": [{"distance": 1000, "duration": 120}]})}
        with mock.patch(HTTP, side_effect=router(routes)):
            self.assertEqual(routing.get_route(self.A, self.B).provider, "osrm")

    @override_settings(ROUTING_PROVIDERS=["google_routes"], GOOGLE_MAPS_API_KEY=SECRET, PROVIDER_DAILY_LIMITS={})
    def test_google_routes_request_is_minimal_and_not_cached(self):
        calls = []
        google = {"computeRoutes": FakeResponse(payload={"routes": [{"distanceMeters": 5000, "duration": "900s"}]})}
        with mock.patch(HTTP, side_effect=router(google, calls)):
            result = routing.get_route(self.A, self.B, "walk")
            routing.get_route(self.A, self.B, "walk")
        self.assertEqual((result.distance_m, result.duration_s), (5000, 900))
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][2]["headers"]["X-Goog-FieldMask"], "routes.duration,routes.distanceMeters")
        self.assertEqual(calls[0][2]["json"]["travelMode"], "WALK")

    @override_settings(ROUTING_PROVIDERS=[])
    def test_endpoint_requires_login_and_validates_input(self):
        url = reverse("route")
        params = {"origin_lat": -12.97, "origin_lng": -38.51, "destination_lat": -13.0, "destination_lng": -38.5}
        self.assertEqual(self.client.get(url, params).status_code, 401)
        self.login(make_user())
        data = self.client.get(url, params).json()
        self.assertTrue(data["estimated"])
        self.assertEqual(self.client.get(url, {**params, "origin_lat": 999}).status_code, 400)


class PurgeCommandTests(ProviderTestBase):
    @override_settings(SEARCH_PROVIDERS=["google_places_restaurants"], GOOGLE_MAPS_API_KEY=SECRET)
    def test_expired_google_offers_are_removed_unless_used_and_then_scrubbed(self):
        from apps.favorites.models import Favorite

        old = timezone.now() - timedelta(days=31)
        base = dict(trip=self.trip, category="restaurant", kind="restaurant", data_kind="real", provider="google_places_restaurants",
                    provider_label="Google", retrieved_at=old, latitude=Decimal("-12.9"), longitude=Decimal("-38.5"),
                    extra={"photo_ref": "places/x/photos/y", "image_credit": "Ana",
                           "photos": [{"source": "google_places", "ref": "places/x/photos/y"}]})
        Offer.objects.create(title="Removível", **base)
        kept = Offer.objects.create(title="Favorito", **base)
        Favorite.objects.create(user=self.user, offer=kept)
        call_command("purge_provider_data", stdout=StringIO())
        self.assertEqual(list(Offer.objects.values_list("title", flat=True)), ["Favorito"])
        kept.refresh_from_db()
        self.assertEqual((kept.latitude, kept.extra), (None, {}))


@override_settings(
    SEARCH_PROVIDERS=["google_places_restaurants", "serpapi_flights", "busbud_buses", "osm_restaurants"],
    ROUTING_PROVIDERS=["osrm"], GOOGLE_MAPS_API_KEY=SECRET, SERPAPI_API_KEY="", BUSBUD_TOKEN="tok", OSM_CONTACT="",
    OSRM_URL="", PROVIDER_DAILY_LIMITS={"google_places": 2},
)
class AdminStatusTests(APITestBase):
    URL = "admin:search_providerstatus_changelist"

    def setUp(self):
        super().setUp()
        from apps.accounts.models import User

        self.admin_user = User.objects.create_superuser("chefe", "chefe@example.com", "S3nha-forte!")

    def states(self):
        from apps.search.services import status

        return {s.api: s for s in status.collect()}

    def test_states_follow_configuration_and_call_log(self):
        s = self.states()
        self.assertEqual(s["google_places"].state[0], "Configurada, ainda sem chamadas")
        self.assertEqual(s["serpapi"].state[0], "Sem credenciais")
        self.assertEqual(s["busbud_buses"].state[0], "Credenciais preenchidas, integração pendente")
        self.assertEqual(s["nominatim"].state[0], "Sem credenciais")
        ProviderCall.objects.create(provider="google_places", operation="text_search", status_code=200, ok=True)
        self.assertEqual(self.states()["google_places"].state[0], "Funcionando")
        ProviderCall.objects.create(provider="google_places", operation="text_search", status_code=403, error="auth")
        s = self.states()["google_places"]
        self.assertEqual(s.state[0], "Cota diária atingida")  # 2 chamadas = limite configurado
        self.assertIn("credenciais recusadas", s.last_error_text)

    @override_settings(PROVIDER_DAILY_LIMITS={})
    def test_failing_last_call_is_flagged(self):
        ProviderCall.objects.create(provider="google_places", operation="text_search", status_code=429, error="retryable")
        self.assertEqual(self.states()["google_places"].state[0], "Com falha na última chamada")

    def test_page_renders_for_staff_without_exposing_secrets_and_makes_no_calls(self):
        self.client.force_login(self.admin_user)
        with mock.patch(HTTP, side_effect=AssertionError("o painel não deve chamar APIs")):
            response = self.client.get(reverse(self.URL))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertIn("GOOGLE_MAPS_API_KEY", html)
        self.assertIn("definida", html)
        self.assertNotIn(SECRET, html)
        self.assertIn("Sem credenciais", html)

    def test_page_requires_staff(self):
        self.assertEqual(self.client.get(reverse(self.URL)).status_code, 302)  # login do admin
        self.client.force_login(make_user("comum"))
        self.assertEqual(self.client.get(reverse(self.URL)).status_code, 302)


@override_settings(
    SEARCH_PROVIDERS=["google_places_restaurants", "serpapi_flights", "busbud_buses", "osm_restaurants"],
    ROUTING_PROVIDERS=["google_routes", "osrm"], GOOGLE_MAPS_API_KEY=SECRET, SERPAPI_API_KEY="", BUSBUD_TOKEN="tok",
    OSM_CONTACT="contato@example.com", OSRM_URL="https://osrm.example", PROVIDER_DAILY_LIMITS={},
)
class ConnectionTestTests(APITestBase):
    def setUp(self):
        super().setUp()
        from apps.accounts.models import User

        self.admin_user = User.objects.create_superuser("chefe", "chefe@example.com", "S3nha-forte!")
        self.client.force_login(self.admin_user)

    def press(self, api, response=None, calls=None):
        """Aciona o botão e devolve as mensagens exibidas ao administrador."""
        routes = response or {"/": FakeResponse(payload={})}
        with mock.patch(HTTP, side_effect=router(routes, calls)):
            reply = self.client.post(reverse("admin:search_providerstatus_test", args=[api]), follow=True)
        self.assertEqual(reply.status_code, 200)
        return [(m.level_tag, str(m)) for m in reply.context["messages"]]

    def test_success_makes_one_minimal_call_and_is_logged(self):
        calls = []
        (level, text), = self.press("google_places", {"places:searchText": FakeResponse(payload={"places": []})}, calls)
        self.assertEqual(level, "success")
        self.assertIn("conexão OK", text)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][2]["headers"]["X-Goog-FieldMask"], "places.id")  # máscara gratuita (só IDs)
        self.assertEqual(calls[0][2]["json"]["pageSize"], 1)
        log = ProviderCall.objects.get()
        self.assertEqual((log.provider, log.operation, log.ok), ("google_places", "ping", True))
        self.assertNotIn(SECRET, text)

    def test_credential_rejected_is_reported_without_leaking_the_key(self):
        (level, text), = self.press("google_places", {"places:searchText": FakeResponse(403)})
        self.assertEqual(level, "error")
        self.assertIn("Credenciais", text)
        self.assertNotIn(SECRET, text)

    def test_missing_credentials_never_calls_the_api(self):
        with mock.patch(HTTP, side_effect=AssertionError("não deve chamar")):
            reply = self.client.post(reverse("admin:search_providerstatus_test", args=["serpapi"]), follow=True)
        (message,) = [str(m) for m in reply.context["messages"]]
        self.assertIn("sem credenciais", message)
        self.assertIn("SERPAPI_API_KEY", message)

    def test_each_testable_api_uses_its_own_cheap_endpoint(self):
        cases = {
            "overpass": ("overpass", {"elements": []}),
            "nominatim": ("nominatim", []),
            "serpapi": None,  # sem credencial neste teste
            "google_routes": ("computeRoutes", {"routes": [{"distanceMeters": 700, "duration": "90s"}]}),
            "osrm": ("osrm.example", {"routes": [{"distance": 700, "duration": 90}]}),
        }
        for api, case in cases.items():
            if case is None:
                continue
            fragment, payload = case
            calls = []
            (level, text), = self.press(api, {fragment: FakeResponse(payload=payload)}, calls)
            self.assertEqual((api, level, len(calls)), (api, "success", 1), text)

    def test_serpapi_ping_checks_account_without_searching_flights(self):
        with override_settings(SERPAPI_API_KEY="test-key"):
            calls = []
            (level, _), = self.press("serpapi", {"/account.json": FakeResponse(payload={})}, calls)
        self.assertEqual(level, "success")
        self.assertIn("/account.json", calls[0][1])

    def test_repeated_clicks_are_throttled_to_protect_quota(self):
        calls = []
        self.press("overpass", {"overpass": FakeResponse(payload={"elements": []})}, calls)
        (level, text), = self.press("overpass", {"overpass": FakeResponse(payload={"elements": []})}, calls)
        self.assertEqual(level, "warning")
        self.assertEqual(len(calls), 1)

    def test_pending_integration_has_no_test_and_no_network(self):
        with mock.patch(HTTP, side_effect=AssertionError("não deve chamar")):
            (level, text), = [(m.level_tag, str(m)) for m in self.client.post(
                reverse("admin:search_providerstatus_test", args=["busbud_buses"]), follow=True).context["messages"]]
        self.assertEqual(level, "info")
        page = self.client.get(reverse("admin:search_providerstatus_changelist"))
        busbud = next(a for a in page.context["apis"] if a.api == "busbud_buses")
        self.assertFalse(busbud.can_test)

    def test_button_requires_post_staff_and_csrf_form_in_page(self):
        url = reverse("admin:search_providerstatus_test", args=["overpass"])
        self.assertEqual(self.client.get(url).status_code, 405)
        html = self.client.get(reverse("admin:search_providerstatus_changelist")).content.decode()
        self.assertIn("Testar conexão", html)
        self.assertIn("csrfmiddlewaretoken", html)
        self.client.logout()
        self.client.force_login(make_user("comum"))
        self.assertEqual(self.client.post(url).status_code, 302)  # não-staff vai para o login


@override_settings(OVERPASS_URLS=["https://a.example/interpreter", "https://b.example/interpreter"], OSM_CONTACT="c@example.com",
                   SEARCH_PROVIDER_BACKOFF_SECONDS=0, PROVIDER_DAILY_LIMITS={})
class OverpassFallbackTests(APITestBase):
    def test_next_server_is_used_when_the_first_is_down(self):
        from apps.search.providers.restaurants.osm import OsmRestaurantProvider

        routes = {"a.example": FakeResponse(502), "b.example": FakeResponse(payload={"elements": []})}
        calls = []
        with mock.patch(HTTP, side_effect=router(routes, calls)), mock.patch("apps.search.services.http.time.sleep"):
            OsmRestaurantProvider().ping(5)
        self.assertEqual([u.split("/")[2] for _, u, _ in calls], ["a.example", "b.example"])

    def test_fails_only_when_every_server_fails(self):
        from apps.search.providers.restaurants.osm import OsmRestaurantProvider

        with mock.patch(HTTP, return_value=FakeResponse(503)), mock.patch("apps.search.services.http.time.sleep"):
            with self.assertRaises(TemporaryProviderError):
                OsmRestaurantProvider().ping(5)


class AdminDescriptionsTests(APITestBase):
    def test_every_listed_api_explains_what_it_does(self):
        from apps.search.services import status

        for api in status.collect():
            self.assertTrue(api.description, f"{api.api} sem descrição")


class ProfileAndPhotoQuotaTests(ProviderTestBase):
    PHOTO = {"/media": FakeResponse(payload={"photoUri": "https://lh3.googleusercontent.com/p/abc"})}

    @override_settings(GOOGLE_MAPS_API_KEY=SECRET, PROVIDER_DAILY_LIMITS={"google_places": 100, "google_places_photos": 1})
    def test_photos_have_their_own_quota_separate_from_place_search(self):
        from apps.search.images import google_places

        with mock.patch(HTTP, side_effect=router(self.PHOTO)):
            google_places.photo_uri("places/ChIJabc/photos/AbC_123", 640)
            with self.assertRaises(ProviderError):
                google_places.photo_uri("places/ChIJabc/photos/AbC_123", 640)  # cota de fotos (1) esgotada
        self.assertEqual(ProviderCall.objects.filter(provider="google_places_photos").count(), 1)
        self.assertFalse(ProviderCall.objects.filter(provider="google_places").exists())  # busca não é afetada

    @override_settings(SEARCH_PROVIDERS=["google_places_restaurants", "osm_restaurants"], GOOGLE_MAPS_API_KEY=SECRET, OSM_CONTACT="c@example.com")
    def test_status_ties_photos_and_nominatim_to_the_enabled_providers(self):
        from apps.search.services import status

        s = {a.api: a for a in status.collect()}
        self.assertEqual(s["google_places_photos"].state[0], "Configurada, ainda sem chamadas")
        self.assertFalse(s["google_places_photos"].can_test)  # cada foto custa uma consulta: sem botão de teste
        self.assertEqual(s["nominatim"].state[0], "Configurada, ainda sem chamadas")
        with override_settings(SEARCH_PROVIDERS=["google_places_restaurants"]):
            s = {a.api: a for a in status.collect()}
            self.assertEqual(s["nominatim"].state[0], "Desligada")  # OSM fora da lista = Nominatim desligado
            self.assertEqual(s["overpass"].state[0], "Desligada")

    def test_default_provider_list_keeps_openstreetmap_off_and_profile_limits_are_valid(self):
        from config.settings import base

        self.assertIn(base.PROVIDER_PROFILE, ("test", "production"))
        self.assertTrue(all(limit > 0 for limit in base.PROVIDER_DAILY_LIMITS.values()))
        self.assertIn("google_places_photos", base._PROFILE_LIMITS["test"])
        self.assertLess(int(base._PROFILE_LIMITS["test"].split("google_places=")[1].split(",")[0]) * 30, 1000)


NOMINATIM_RESTAURANTS = FakeResponse(payload=[
    {"osm_type": "node", "osm_id": 11, "category": "amenity", "type": "restaurant", "name": "Babel", "lat": "-19.92", "lon": "-43.94",
     "address": {"road": "Rua A", "house_number": "10", "suburb": "Centro"},
     "extratags": {"website": "https://babel.example", "opening_hours": "Mo-Su 11:00-22:00", "cuisine": "brazilian"}},
    {"osm_type": "node", "osm_id": 12, "category": "amenity", "type": "cafe", "name": "Café & Bolo", "lat": "-19.93", "lon": "-43.95",
     "address": {}, "extratags": None},
    {"osm_type": "node", "osm_id": 13, "category": "shop", "type": "bakery", "name": "Padaria fora da categoria", "lat": "-19.9", "lon": "-43.9", "address": {}},
    {"osm_type": "node", "osm_id": 14, "category": "amenity", "type": "restaurant", "name": "", "lat": "-19.9", "lon": "-43.9", "address": {}},
])


@override_settings(SEARCH_PROVIDERS=["nominatim_restaurants", "nominatim_accommodations", "demo_restaurants"], OSM_CONTACT="c@example.com", PROVIDER_DAILY_LIMITS={})
class NominatimPlacesTests(ProviderTestBase):
    def test_free_places_search_without_overpass_or_keys(self):
        calls = []
        with mock.patch(HTTP, side_effect=router({"nominatim": NOMINATIM_RESTAURANTS}, calls)):
            job = self.run_search(self.trip, ["restaurant"])
        titles = {o.title: o for o in job.offers.filter(category="restaurant")}
        self.assertEqual(set(titles), {"Babel", "Café & Bolo"})  # fora da categoria e sem nome são descartados
        babel = titles["Babel"]
        self.assertEqual((babel.provider, babel.data_kind, babel.price, babel.rating), ("nominatim_restaurants", "real", None, None))
        self.assertEqual((babel.address, babel.booking_url), ("Rua A 10, Centro", "https://babel.example"))
        self.assertFalse(job.offers.filter(provider="demo_restaurants").exists())  # demonstração sai de cena
        self.assertTrue(all("overpass" not in c[1] for c in calls))
        self.assertEqual(calls[0][2]["headers"]["User-Agent"], "TripRoteiro/1.0 (c@example.com)")
        self.assertEqual(calls[0][2]["params"]["q"], f"restaurant in {self.trip.destination}")

    def test_accommodation_phrases_follow_the_trip_preference(self):
        self.trip.accommodation_type = "hostel"
        self.trip.save()
        calls = []
        with mock.patch(HTTP, side_effect=router({"nominatim": FakeResponse(payload=[])}, calls)):
            self.run_search(self.trip, ["accommodation"])
        self.assertEqual([c[2]["params"]["q"].split(" in ")[0] for c in calls], ["hostel"])

    def test_one_failing_phrase_does_not_drop_the_others(self):
        responses = iter([NOMINATIM_RESTAURANTS, FakeResponse(503), FakeResponse(503)])
        with mock.patch(HTTP, side_effect=lambda *a, **k: next(responses)), mock.patch("apps.search.services.http.time.sleep"):
            job = self.run_search(self.trip, ["restaurant"])
        self.assertEqual(job.status, "completed")
        self.assertEqual(job.offers.filter(category="restaurant").count(), 2)

    def test_all_phrases_failing_is_reported(self):
        with mock.patch(HTTP, return_value=FakeResponse(503)), mock.patch("apps.search.services.http.time.sleep"):
            job = self.run_search(self.trip, ["restaurant"])
        self.assertEqual(job.status, "failed")

    @override_settings(SEARCH_PROVIDERS=["google_places_restaurants", "nominatim_restaurants", "demo_restaurants"], GOOGLE_MAPS_API_KEY=SECRET)
    def test_nominatim_steps_aside_when_google_is_active(self):
        self.assertEqual([p.name for p in get_providers()], ["google_places_restaurants"])

    @override_settings(SEARCH_PROVIDERS=["google_places_restaurants", "nominatim_restaurants", "demo_restaurants"], GOOGLE_MAPS_API_KEY="")
    def test_nominatim_runs_when_google_has_no_key(self):
        self.assertEqual([p.name for p in get_providers()], ["nominatim_restaurants"])


COMMONS_FILES = FakeResponse(payload={"query": {"pages": [
    {"index": 1, "title": "File:Museu Mineiro fachada.jpg", "imageinfo": [{
        "mime": "image/jpeg", "thumburl": "https://upload.wikimedia.org/a/800px-fachada.jpg",
        "descriptionurl": "https://commons.wikimedia.org/wiki/File:Museu_Mineiro_fachada.jpg",
        "extmetadata": {"Artist": {"value": "<a href='x'>Ana Souza</a>"}, "LicenseShortName": {"value": "CC BY-SA 4.0"}}}]},
    {"index": 2, "title": "File:Rua qualquer 123.jpg", "imageinfo": [{
        "mime": "image/jpeg", "thumburl": "https://upload.wikimedia.org/b/800px-rua.jpg", "descriptionurl": "https://commons.wikimedia.org/wiki/File:Rua.jpg",
        "extmetadata": {"LicenseShortName": {"value": "CC0"}}}]},
    {"index": 3, "title": "File:Museu Mineiro sala.png", "imageinfo": [{
        "mime": "image/png", "thumburl": "https://upload.wikimedia.org/c/800px-sala.png", "descriptionurl": "https://commons.wikimedia.org/wiki/File:Sala.png",
        "extmetadata": {"LicenseShortName": {"value": "CC0"}}}]},
    {"index": 4, "title": "File:Museu Mineiro planta.pdf", "imageinfo": [{
        "mime": "application/pdf", "thumburl": "https://upload.wikimedia.org/d/planta.png", "descriptionurl": "x"}]},
]}})


@override_settings(OSM_CONTACT="c@example.com", PLACE_PHOTOS_MAX=3, WIKIMEDIA_PHOTOS=True, WIKIMEDIA_LOOKUPS_PER_SEARCH=8, PROVIDER_DAILY_LIMITS={})
class PlacePhotosTests(APITestBase):
    def attraction(self, title="Museu Mineiro", **extra):
        from apps.search.providers.base import OfferData

        return OfferData(category="attraction", kind="attraction", title=title, data_kind="real",
                         latitude=Decimal("-19.93"), longitude=Decimal("-43.94"), extra=extra)

    def enrich(self, offers, response=COMMONS_FILES, calls=None):
        from apps.search.services import place_photos

        with mock.patch(HTTP, side_effect=router({"commons.wikimedia.org": response}, calls)):
            place_photos.enrich(offers)

    def test_nearby_files_are_kept_only_when_their_title_names_the_place(self):
        offer = self.attraction()
        self.enrich([offer])
        urls = [p["url"] for p in offer.extra["photos"]]
        self.assertEqual(urls, ["https://upload.wikimedia.org/a/800px-fachada.jpg", "https://upload.wikimedia.org/c/800px-sala.png"])
        first = offer.extra["photos"][0]
        self.assertEqual(first["credit"], "Ana Souza / Wikimedia Commons (CC BY-SA 4.0)")
        self.assertTrue(first["credit_url"].startswith("https://commons.wikimedia.org/wiki/File:"))
        self.assertEqual(offer.image_url, urls[0])

    def test_commons_category_gives_the_places_own_photos_without_name_matching(self):
        offer = self.attraction(title="Igreja", commons_category="Igreja de Sao Francisco")
        calls = []
        self.enrich([offer], calls=calls)
        self.assertEqual(len(offer.extra["photos"]), 3)  # limite PLACE_PHOTOS_MAX; o título da foto não precisa citar o nome
        self.assertEqual(calls[0][2]["params"]["generator"], "categorymembers")

    def test_restaurants_without_commons_data_trigger_no_lookup(self):
        from apps.search.providers.base import OfferData

        restaurant = OfferData(category="restaurant", kind="restaurant", title="Babel", data_kind="real",
                               latitude=Decimal("-19.9"), longitude=Decimal("-43.9"))
        calls = []
        self.enrich([restaurant], calls=calls)
        self.assertEqual((calls, restaurant.extra["photos"]), ([], []))

    def test_existing_photos_count_toward_the_limit_and_lookups_are_cached(self):
        offer = self.attraction(photos=[{"source": "url", "url": "https://x.example/a.jpg", "credit": "", "credit_url": ""}])
        calls = []
        self.enrich([offer], calls=calls)
        self.assertEqual(len(offer.extra["photos"]), 3)  # 1 existente + 2 novas
        self.assertEqual(len(calls), 1)
        self.enrich([self.attraction(photos=[{"source": "url", "url": "https://x.example/a.jpg", "credit": "", "credit_url": ""}])], calls=calls)
        self.assertEqual(len(calls), 1)  # mesmo lugar e mesma lacuna: vem do cache

    @override_settings(WIKIMEDIA_LOOKUPS_PER_SEARCH=2)
    def test_lookup_budget_per_search_limits_calls(self):
        offers = [self.attraction(title=f"Museu Mineiro {n}") for n in range(5)]
        calls = []
        self.enrich(offers, calls=calls)
        self.assertEqual(len(calls), 2)

    def test_failures_never_break_the_search(self):
        offer = self.attraction()
        self.enrich([offer], response=FakeResponse(503))
        self.assertEqual(offer.extra["photos"], [])

    @override_settings(WIKIMEDIA_PHOTOS=False)
    def test_can_be_turned_off(self):
        offer = self.attraction()
        calls = []
        self.enrich([offer], calls=calls)
        self.assertEqual(calls, [])


@override_settings(SEARCH_PROVIDERS=["google_places_attractions"], GOOGLE_MAPS_API_KEY=SECRET, PLACE_PHOTOS_MAX=3, PROVIDER_DAILY_LIMITS={}, WIKIMEDIA_PHOTOS=False)
class GoogleGalleryTests(ProviderTestBase):
    def place(self, count=5):
        return {
            "id": "ChIJx", "displayName": {"text": "Museu"}, "location": {"latitude": -19.9, "longitude": -43.9},
            "photos": [{"name": f"places/ChIJx/photos/P{n}", "authorAttributions": [{"displayName": f"Autor {n}", "uri": f"https://maps.google.com/u/{n}"}]}
                       for n in range(count)] + [{"name": "invalido"}],
        }

    def search(self, place):
        with mock.patch(HTTP, side_effect=router({"places:searchText": FakeResponse(payload={"places": [place]})})):
            job = self.run_search(self.trip, ["attraction"])
        self.login(self.user)
        data = self.client.get(reverse("search-offers", args=[job.pk]), {"category": "attraction"}).json()["results"][0]
        return job.offers.get(), data

    def test_gallery_has_up_to_the_limit_with_signed_links_and_credits(self):
        offer, data = self.search(self.place())
        self.assertEqual(len(offer.extra["photos"]), 3)
        self.assertEqual([i["credit"] for i in data["images"]], ["Autor 0", "Autor 1", "Autor 2"])
        for index, image in enumerate(data["images"]):
            self.assertIn("/photo/?t=", image["url"])
            self.assertTrue(image["url"].endswith(f"&i={index}"))
            self.assertNotIn(SECRET, image["url"])
        self.assertEqual(data["image_url"], data["images"][0]["url"])  # atalho da primeira foto

    def test_each_index_resolves_its_own_photo_and_bad_index_is_404(self):
        offer, data = self.search(self.place())
        self.client.force_authenticate(None)
        base = data["images"][0]["url"].split("testserver")[1].rsplit("&i=", 1)[0]
        media = {"/media": FakeResponse(payload={"photoUri": "https://lh3.googleusercontent.com/p/z"})}
        with mock.patch(HTTP, side_effect=router(media)) as fake:
            self.assertEqual(self.client.get(f"{base}&i=2").status_code, 302)
            self.assertIn("P2", fake.call_args.args[1])  # a foto de índice 2
            self.assertEqual(self.client.get(f"{base}&i=3").status_code, 404)
            self.assertEqual(self.client.get(f"{base}&i=abc").status_code, 404)
            self.assertEqual(self.client.get(f"{base}&i=-1").status_code, 404)

    @override_settings(PLACE_PHOTOS_MAX=1)
    def test_limit_is_configurable_to_save_quota(self):
        offer, data = self.search(self.place())
        self.assertEqual(len(data["images"]), 1)

    def test_place_without_photos_has_empty_gallery(self):
        offer, data = self.search({**self.place(0), "photos": []})
        self.assertEqual((data["images"], data["image_url"]), ([], ""))


@override_settings(SEARCH_PROVIDERS=["google_places_attractions", "google_places_restaurants"], GOOGLE_MAPS_API_KEY=SECRET, OSM_CONTACT="c@example.com",
                   PLACE_PHOTOS_MAX=3, PROVIDER_DAILY_LIMITS={})
class GoogleWithoutPhotosTests(ProviderTestBase):
    PLACE = {"id": "ChIJq", "displayName": {"text": "Museu Mineiro"}, "location": {"latitude": -19.93, "longitude": -43.94}}

    def test_attractions_without_google_photos_only_get_commons_pictures_that_name_the_place(self):
        routes = {"places:searchText": FakeResponse(payload={"places": [self.PLACE]}), "commons.wikimedia.org": COMMONS_FILES}
        with mock.patch(HTTP, side_effect=router(routes)):
            offer = self.run_search(self.trip, ["attraction"]).offers.get()
        self.assertEqual(len(offer.extra["photos"]), 2)  # "Rua qualquer" e o PDF ficam de fora
        from apps.search.services.photos import photo_entries

        self.assertEqual(len(photo_entries(offer)), 2)

    def test_one_shared_word_is_not_enough_to_use_a_picture(self):
        other = {**self.PLACE, "displayName": {"text": "Museu da Moda"}}
        routes = {"places:searchText": FakeResponse(payload={"places": [other]}), "commons.wikimedia.org": COMMONS_FILES}
        with mock.patch(HTTP, side_effect=router(routes)):
            offer = self.run_search(self.trip, ["attraction"]).offers.get()
        self.assertEqual(offer.extra["photos"], [])
        self.assertFalse(offer.image_url)

    def test_restaurants_without_google_photos_do_not_get_unrelated_pictures(self):
        routes = {"places:searchText": FakeResponse(payload={"places": [{**self.PLACE, "displayName": {"text": "Babel"}}]})}
        with mock.patch(HTTP, side_effect=router(routes)):  # qualquer chamada ao Commons falharia o teste
            job = self.run_search(self.trip, ["restaurant"])
        self.assertEqual(job.offers.get().extra["photos"], [])

    def test_old_google_offers_hide_commons_enrichment(self):
        from apps.search.services.photos import photo_entries

        routes = {"places:searchText": FakeResponse(payload={"places": [self.PLACE]}),
                  "commons.wikimedia.org": FakeResponse(payload={})}
        with mock.patch(HTTP, side_effect=router(routes)):
            offer = self.run_search(self.trip, ["attraction"]).offers.get()
        offer.image_url = "https://upload.wikimedia.org/old.jpg"
        offer.extra["photos"] = [{"source": "url", "url": offer.image_url, "credit": "Autor / Wikimedia Commons"}]
        self.assertEqual(photo_entries(offer), [])

    def test_old_osm_offers_keep_only_photos_from_provider_tags(self):
        from types import SimpleNamespace

        from apps.search.services.photos import photo_entries

        direct = "https://commons.wikimedia.org/wiki/Special:FilePath/local.jpg"
        offer = SimpleNamespace(provider="osm_attractions", image_url=direct, extra={"photos": [
            {"source": "url", "url": direct, "credit": "Wikimedia Commons"},
            {"source": "url", "url": "https://upload.wikimedia.org/extra.jpg", "credit": "Autor / Wikimedia Commons"},
        ]})
        self.assertEqual([p["url"] for p in photo_entries(offer)], [direct])
        offer.extra["photos"] = offer.extra["photos"][1:]
        offer.image_url = "https://upload.wikimedia.org/extra.jpg"
        self.assertEqual(photo_entries(offer), [])


@override_settings(SEARCH_PROVIDERS=["serpapi_flights", "google_places_restaurants"], SERPAPI_API_KEY="k-secreta", GOOGLE_MAPS_API_KEY="g",
                   ROUTING_PROVIDERS=[], PROVIDER_DAILY_LIMITS={"serpapi": 50})
class RealQuotaAdminTests(APITestBase):
    ACCOUNT = {"plan_name": "Free Plan", "searches_per_month": 250, "total_searches_left": 237, "this_month_usage": 13,
               "plan_renewal_date": "2027-01-01", "account_rate_limit_per_hour": 250, "account_email": "dono@example.com"}

    def setUp(self):
        super().setUp()
        from apps.accounts.models import User

        self.client.force_login(User.objects.create_superuser("chefe", "chefe@example.com", "S3nha-forte!"))

    def page(self, account=None, calls=None):
        routes = {"account.json": FakeResponse(payload=self.ACCOUNT if account is None else account)}
        with mock.patch(HTTP, side_effect=router(routes, calls)):
            return self.client.get(reverse("admin:search_providerstatus_changelist"))

    def test_shows_real_serpapi_quota_without_leaking_account_data(self):
        calls = []
        page = self.page(calls=calls)
        html = page.content.decode()
        self.assertIn("237 de 250 restantes", html)
        self.assertIn("13 usadas no mês", html)
        self.assertNotIn("dono@example.com", html)
        self.assertNotIn("k-secreta", html)
        self.assertEqual(calls[0][2]["params"]["api_key"], "k-secreta")  # a chave só viaja na chamada
        self.assertIn("Cloud Console", html)  # Google não informa cota por API: mostra onde consultar

    def test_quota_is_cached_and_not_counted_as_a_search(self):
        calls = []
        self.page(calls=calls)
        self.page(calls=calls)
        self.assertEqual(len(calls), 1)  # cache de 5 minutos
        self.assertEqual(http.calls_today("serpapi"), 0)  # a consulta à conta não gasta o limite local de buscas

    def test_exhausted_monthly_quota_changes_state(self):
        page = self.page(account={**self.ACCOUNT, "total_searches_left": 0})
        serp = next(a for a in page.context["apis"] if a.api == "serpapi")
        self.assertEqual(serp.state[0], "Cota mensal esgotada")

    def test_account_failure_degrades_gracefully(self):
        with mock.patch(HTTP, return_value=FakeResponse(status=500)), override_settings(SEARCH_PROVIDER_MAX_ATTEMPTS=1):
            page = self.client.get(reverse("admin:search_providerstatus_changelist"))
        self.assertEqual(page.status_code, 200)
        self.assertIn("Cota real indisponível", page.content.decode())
