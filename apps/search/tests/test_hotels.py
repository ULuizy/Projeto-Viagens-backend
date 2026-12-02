"""Comparação de preços sob demanda e "carregar mais" (chamadas HTTP simuladas)."""

from unittest import mock

from django.test import override_settings
from django.urls import reverse

from apps.search.models import Offer, ProviderCall
from common.testing import APITestBase, make_trip, make_user

from .test_providers import HTTP, FakeResponse, router


def hotel(name, token, night=300):
    return {"name": name, "type": "hotel", "property_token": token, "rate_per_night": {"extracted_lowest": night}}


def price(source, night, link="https://www.google.com/travel/lodging/clk?x=" + "a" * 1200):
    return {"source": source, "link": link, "rate_per_night": {"extracted_lowest": night}}


def serpapi(kwargs):
    params = kwargs["params"]
    if params.get("property_token"):
        return FakeResponse(payload={
            "prices": [price("Booking.com", 312), price("Agoda", 200), price("Inseguro", 150, "javascript:alert(1)")],
            "featured_prices": [price("Booking.com", 999), price("Hotels.com", 282)],
        })
    if params.get("next_page_token") == "P2":
        return FakeResponse(payload={"properties": [hotel("Hotel A", "a"), hotel("Pousada C", "c")]})
    return FakeResponse(payload={
        "properties": [hotel("Hotel A", "a"), hotel("Hotel B", "b")], "serpapi_pagination": {"next_page_token": "P2"},
    })


@override_settings(SEARCH_PROVIDERS=["serpapi_hotels"], SERPAPI_API_KEY="k", PROVIDER_DAILY_LIMITS={}, AFFILIATE_PARTNERS=[])
class HotelsOnDemandTests(APITestBase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch(HTTP, router({"serpapi.com": serpapi}))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.user = self.login(make_user())
        self.trip = make_trip(self.user, destination="Salvador")
        self.job = self.run_search(self.trip, ["accommodation"])

    def test_compares_prices_per_site_once_without_changing_the_offer(self):
        offer = Offer.objects.get(title="Hotel A")
        url = reverse("offer-deals", args=[offer.pk])
        data = self.client.post(url).json()
        self.assertEqual([(d["source"], d["rate_per_night"]) for d in data["deals"]],
                         [("Inseguro", "150.00"), ("Agoda", "200.00"), ("Hotels.com", "282.00"), ("Booking.com", "312.00")])
        self.assertEqual(data["deals"][0]["url"], "")  # só https
        self.assertTrue(data["deals"][1]["url"].startswith("https://www.google.com/"))
        self.client.post(url)
        self.assertEqual(ProviderCall.objects.filter(operation="hotel_details").count(), 1)  # cache do fornecedor
        offer.refresh_from_db()
        self.assertEqual(offer.extra["deals"], [])

    def test_loads_the_next_page_without_duplicates_until_the_last(self):
        status_url = reverse("search-job", args=[self.job.pk])
        before = self.client.get(status_url).json()
        self.assertTrue(before["has_more_accommodations"])
        self.assertNotIn("next_page", before["provider_results"][0])
        url = reverse("search-more", args=[self.job.pk])
        after = self.client.post(url).json()
        self.assertEqual((after["offers_count"], after["has_more_accommodations"]), (3, False))
        self.assertEqual(sorted(self.job.offers.values_list("title", flat=True)), ["Hotel A", "Hotel B", "Pousada C"])
        self.assertEqual(self.client.post(url).status_code, 404)

    def test_source_failure_is_502_and_keeps_the_next_page(self):
        with mock.patch(HTTP, router({"serpapi.com": FakeResponse(payload={"error": "x"})})):
            self.assertEqual(self.client.post(reverse("search-more", args=[self.job.pk])).status_code, 502)
        self.job.refresh_from_db()
        self.assertEqual(self.job.provider_results[0]["next_page"], "P2")

    def test_other_users_cannot_spend_calls_on_my_search(self):
        offer = Offer.objects.get(title="Hotel A")
        self.login(make_user("bia"))
        calls = ProviderCall.objects.count()
        self.assertEqual(self.client.post(reverse("offer-deals", args=[offer.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("search-more", args=[self.job.pk])).status_code, 404)
        self.assertEqual(ProviderCall.objects.count(), calls)
