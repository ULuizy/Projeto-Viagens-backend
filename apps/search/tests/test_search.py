from decimal import Decimal
from unittest import mock

from celery.exceptions import SoftTimeLimitExceeded
from django.test import override_settings

from apps.search.models import Offer, SearchJob
from apps.search.pricing import estimate_total
from apps.search.providers.base import BaseProvider, OfferData, ProviderError, TemporaryProviderError
from apps.search.tasks import run_search_job
from common.testing import DEMO_PROVIDERS, APITestBase, make_trip, make_user

MODULE = "apps.search.tests.test_search"


class FailingProvider(BaseProvider):
    name = "failing"
    label = "Fonte sem credenciais"
    categories = (Offer.Category.ATTRACTION,)

    def search(self, query, categories, timeout):
        raise ProviderError("Credenciais não configuradas.")


class FlakyProvider(BaseProvider):
    """Falha transitoriamente nas primeiras chamadas (simula HTTP 429/timeout)."""

    name = "flaky"
    label = "Fonte instável"
    categories = (Offer.Category.RESTAURANT,)
    failures = 0
    calls = 0

    def search(self, query, categories, timeout):
        type(self).calls += 1
        if type(self).calls <= type(self).failures:
            raise TemporaryProviderError("429")
        return [
            OfferData(category="restaurant", kind="restaurant", title="Real", data_kind="real", price=Decimal("50"),
                      booking_url="https://example.com/r"),
            OfferData(category="restaurant", kind="restaurant", title="Inseguro", data_kind="real",
                      price=Decimal("50"), booking_url="javascript:alert(1)"),
        ]


class SearchJobTests(APITestBase):
    def setUp(self):
        super().setUp()
        self.trip = make_trip(make_user())
        FlakyProvider.calls = 0
        FlakyProvider.failures = 0

    def test_demo_search_completes_with_all_categories_marked_as_demo(self):
        job = self.run_search(self.trip)
        self.assertEqual(job.status, SearchJob.Status.COMPLETED)
        offers = job.offers.all()
        self.assertEqual(set(offers.values_list("data_kind", flat=True)), {Offer.DataKind.DEMO})
        self.assertFalse(offers.exclude(booking_url="").exists())  # demo nunca tem link de compra
        self.assertEqual(set(offers.values_list("category", flat=True)), set(Offer.Category.values))
        self.assertEqual(job.offers_count, offers.count())

    def test_transport_preference_skips_unrelated_provider(self):
        self.trip.transport_preference = "bus"
        self.trip.save()
        job = self.run_search(self.trip, ["transport"])
        self.assertEqual(set(job.offers.values_list("kind", flat=True)), {"bus"})
        statuses = {r["provider"]: r["status"] for r in job.provider_results}
        self.assertEqual(statuses, {"demo_flights": "skipped", "demo_buses": "ok"})

    @override_settings(SEARCH_PROVIDERS=DEMO_PROVIDERS + [f"{MODULE}.FailingProvider"])
    def test_partial_results_when_a_provider_fails(self):
        job = self.run_search(self.trip)
        self.assertEqual(job.status, SearchJob.Status.PARTIAL)
        failed = [r for r in job.provider_results if r["status"] == "error"]
        self.assertEqual(failed[0]["message"], "Credenciais não configuradas.")
        self.assertTrue(job.offers.filter(provider="demo_attractions").exists())

    @override_settings(SEARCH_PROVIDERS=[f"{MODULE}.FlakyProvider"], SEARCH_PROVIDER_MAX_ATTEMPTS=3)
    def test_transient_errors_are_retried_with_limit(self):
        FlakyProvider.failures = 2
        job = self.run_search(self.trip, ["restaurant"])
        self.assertEqual(job.status, SearchJob.Status.COMPLETED)
        self.assertEqual(FlakyProvider.calls, 3)

        FlakyProvider.calls, FlakyProvider.failures = 0, 99
        self.trip.travelers = 3  # nova consulta (fora do cache)
        self.trip.save()
        job = self.run_search(self.trip, ["restaurant"])
        self.assertEqual(job.status, SearchJob.Status.FAILED)
        self.assertEqual(FlakyProvider.calls, 3)

    @override_settings(SEARCH_PROVIDERS=[f"{MODULE}.FlakyProvider"])
    def test_cache_reuses_results_and_keeps_original_retrieval_date(self):
        first = self.run_search(self.trip, ["restaurant"])
        first_retrieved_at = first.offers.first().retrieved_at
        second = self.run_search(self.trip, ["restaurant"])
        self.assertEqual(FlakyProvider.calls, 1)
        self.assertTrue(second.provider_results[0]["cached"])
        self.assertEqual(second.offers.first().retrieved_at, first_retrieved_at)
        self.assertEqual(self.trip.offers.count(), 2)  # substituídas, não duplicadas

    @override_settings(SEARCH_PROVIDERS=[f"{MODULE}.FlakyProvider"])
    def test_unsafe_links_are_dropped(self):
        job = self.run_search(self.trip, ["restaurant"])
        links = dict(job.offers.values_list("title", "booking_url"))
        self.assertEqual(links, {"Real": "https://example.com/r", "Inseguro": ""})

    def test_task_is_idempotent(self):
        job = self.run_search(self.trip)
        count = self.trip.offers.count()
        run_search_job(job.pk)  # reentrega da mesma mensagem
        job.refresh_from_db()
        self.assertEqual(self.trip.offers.count(), count)
        self.assertEqual(job.status, SearchJob.Status.COMPLETED)

    def test_soft_time_limit_keeps_partial_results(self):
        job = SearchJob.objects.create(trip=self.trip, categories=["attraction"])
        with mock.patch("apps.search.tasks.execute_search_job", side_effect=SoftTimeLimitExceeded()):
            run_search_job(job.pk)
        job.refresh_from_db()
        self.assertEqual(job.status, SearchJob.Status.FAILED)
        self.assertIn("Tempo limite", job.message)

    def test_research_keeps_old_results_of_failed_provider(self):
        self.run_search(self.trip)
        with mock.patch(
            "apps.search.providers.attractions.demo.DemoAttractionProvider.search", side_effect=ProviderError("x")
        ), override_settings(SEARCH_CACHE_TTL=0):
            self.run_search(self.trip)
        self.assertTrue(self.trip.offers.filter(category="attraction").exists())

    def test_estimate_total_respects_price_unit(self):
        # 2 viajantes, 3 noites
        cases = [
            (Offer.PriceUnit.PER_NIGHT, Decimal("300.00")),
            (Offer.PriceUnit.PER_PERSON, Decimal("200.00")),
            (Offer.PriceUnit.PER_STAY, Decimal("100.00")),
            (Offer.PriceUnit.PER_GROUP, Decimal("100.00")),
        ]
        for unit, expected in cases:
            self.assertEqual(estimate_total(Offer(price=Decimal("100"), price_unit=unit), self.trip), expected)
        self.assertIsNone(estimate_total(Offer(price=None, price_unit=Offer.PriceUnit.PER_STAY), self.trip))


class SearchApiTests(APITestBase):
    def setUp(self):
        super().setUp()
        self.user = self.login(make_user())
        self.trip = make_trip(self.user)

    def start(self, trip=None, **data):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(f"/api/v1/trips/{(trip or self.trip).pk}/search/", data, format="json")

    def test_start_poll_and_compare(self):
        response = self.start(categories=["transport", "accommodation"])
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.data["status"], "pending")
        job_id = response.data["id"]

        status = self.client.get(f"/api/v1/search/{job_id}/").data
        self.assertEqual(status["status"], "completed")
        self.assertTrue(status["is_finished"])
        self.assertTrue(status["contains_demo"])
        self.assertGreater(status["category_counts"]["transport"], 0)
        self.assertEqual(status["category_counts"]["restaurant"], 0)
        self.assertEqual(self.client.get(f"/api/v1/trips/{self.trip.pk}/search/").data["id"], job_id)

        url = f"/api/v1/search/{job_id}/offers/"
        data = self.client.get(url, {"category": "transport", "direction": "outbound"}).data
        self.assertIn("cheapest", data["highlight_criteria"])
        offers = data["results"]
        self.assertTrue(all(o["direction"] == "outbound" for o in offers))
        totals = [Decimal(o["estimated_total"]) for o in offers]
        self.assertEqual(totals, sorted(totals))
        self.assertIn("cheapest", offers[0]["highlights"])
        self.assertTrue(any("fastest" in o["highlights"] for o in offers))

        lodging = self.client.get(url, {"category": "accommodation", "min_rating": "4.5", "sort": "-rating"}).data
        self.assertTrue(all(Decimal(o["rating"]) >= Decimal("4.5") for o in lodging["results"]))
        for offer in lodging["results"]:
            if "best_value" in offer["highlights"]:
                self.assertGreaterEqual(Decimal(offer["rating"]), Decimal("4.0"))

    def test_best_value_sort_puts_best_value_first(self):
        job_id = self.start().data["id"]
        offers = self.client.get(
            f"/api/v1/search/{job_id}/offers/", {"category": "accommodation", "sort": "best_value"}
        ).data["results"]
        flags = ["best_value" in o["highlights"] for o in offers]
        self.assertTrue(flags[0])
        self.assertEqual(flags, sorted(flags, reverse=True))

    def test_invalid_filter_rejected(self):
        job_id = self.start().data["id"]
        response = self.client.get(f"/api/v1/search/{job_id}/offers/", {"category": "foo"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("category", response.data["fields"])

    def test_no_search_yet_returns_404(self):
        self.assertEqual(self.client.get(f"/api/v1/trips/{self.trip.pk}/search/").status_code, 404)

    def test_cannot_access_other_users_search(self):
        other_trip = make_trip(make_user("bia"))
        self.assertEqual(self.start(other_trip).status_code, 404)
        job = self.run_search(other_trip, ["attraction"])
        self.assertEqual(self.client.get(f"/api/v1/search/{job.pk}/").status_code, 404)
        response = self.client.get(f"/api/v1/search/{job.pk}/offers/", {"category": "attraction"})
        self.assertEqual(response.status_code, 404)
