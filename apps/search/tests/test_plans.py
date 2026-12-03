from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

from django.contrib import admin
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.search.models import UsageCounter
from apps.search.providers.base import ProviderError
from apps.search.services import usage
from common.testing import APITestBase, make_trip, make_user

LIMITS = {"free": {"search": 2, "deals": 1, "ai": 1}, "pass": {"search": 3}, "agency": {"search": 80}}


@override_settings(PLAN_LIMITS=LIMITS)
class PlanTests(APITestBase):
    def setUp(self):
        super().setUp()
        self.user = self.login(make_user())
        self.trip = make_trip(self.user)

    def search(self):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("trip-search", args=[self.trip.pk]))

    def set_plan(self, plan, changed=("plan",)):
        self.user.plan = plan
        admin.site._registry[User].save_model(None, self.user, SimpleNamespace(changed_data=list(changed)), True)

    def test_public_plans_reflect_the_configuration(self):
        self.client.force_authenticate(None)
        plans = self.client.get("/api/v1/plans/").json()
        self.assertEqual(plans["free"], {"searches": 2, "comparisons": 1, "ai": 1})
        self.assertEqual(plans["pass_plan"]["searches"], 3)

    def test_quota_is_monthly_and_per_account(self):
        yesterday_or_first = timezone.localdate().replace(day=1)
        UsageCounter.objects.create(user=self.user, action="search", day=yesterday_or_first, count=1)
        UsageCounter.objects.create(user=self.user, action="search", day=yesterday_or_first - timedelta(days=1), count=9)
        self.assertEqual(self.search().status_code, 202)
        self.trip = make_trip(self.user, destination="Recife")
        refused = self.search()
        self.assertEqual((refused.status_code, refused.json()["code"]), (429, "plan_limit"))

    def test_plan_set_in_admin_raises_the_limit_and_expires(self):
        self.search(), self.search()
        self.assertEqual(self.search().status_code, 429)
        self.set_plan(User.Plan.PASS)
        self.assertAlmostEqual((self.user.plan_expires_at - self.user.plan_started_at).days, 90)
        self.assertEqual(self.search().status_code, 202)
        mine = self.client.get("/api/v1/plans/me/").json()
        self.assertEqual((mine["plan"], mine["items"][0]["used"], mine["items"][0]["limit"]), ("pass", 1, 3))
        self.user.plan_expires_at = timezone.now() - timedelta(minutes=1)
        self.user.save()
        self.assertEqual(self.client.get("/api/v1/auth/me/").json()["plan"], "free")
        self.assertEqual(self.search().status_code, 429)

    def test_agency_does_not_expire_and_free_clears_dates(self):
        self.set_plan(User.Plan.AGENCY)
        self.assertIsNone(self.user.plan_expires_at)
        self.set_plan(User.Plan.FREE)
        self.assertIsNone(self.user.plan_started_at)

    def test_user_cannot_change_own_plan(self):
        self.client.patch("/api/v1/auth/me/", {"plan": "agency"}, format="json")
        self.user.refresh_from_db()
        self.assertEqual(self.user.plan, "free")

    def test_admin_pages_show_the_plan(self):
        boss = User.objects.create_superuser("chefe", "chefe@example.com", "S3nha-forte!")
        self.client.force_login(boss)
        self.assertContains(self.client.get(reverse("admin:accounts_user_changelist")), "Passe Viagem")
        self.assertContains(self.client.get(reverse("admin:accounts_user_change", args=[self.user.pk])), "so no período")

    def test_a_search_that_fails_entirely_is_refunded(self):
        with mock.patch("apps.search.services.search_jobs.fetch_items", side_effect=ProviderError("fora")):
            self.assertEqual(self.search().status_code, 202)
        self.assertEqual(usage.plan_status(self.user)["items"][0]["used"], 0)


@override_settings(PLAN_LIMITS=LIMITS, SEARCH_ON_DEMAND_CATEGORIES=["restaurant", "attraction"])
class OnDemandTests(APITestBase):
    def setUp(self):
        super().setUp()
        self.user = self.login(make_user())
        self.trip = make_trip(self.user)
        with self.captureOnCommitCallbacks(execute=True):
            self.job = self.client.post(reverse("trip-search", args=[self.trip.pk])).json()["id"]

    def fetch(self, *categories):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(f"/api/v1/search/{self.job}/categories/", {"categories": list(categories)}, format="json")

    def state(self):
        return self.client.get(f"/api/v1/search/{self.job}/").json()

    def test_categories_are_fetched_when_opened_without_using_quota(self):
        before = self.state()
        self.assertEqual(before["pending_categories"], ["attraction", "restaurant"])
        self.assertEqual(before["category_counts"]["restaurant"], 0)
        self.assertEqual(self.fetch("restaurant").status_code, 202)
        after = self.state()
        self.assertEqual((after["status"], after["pending_categories"]), ("completed", ["attraction"]))
        self.assertGreater(after["category_counts"]["restaurant"], 0)
        self.assertEqual(after["category_counts"]["transport"], before["category_counts"]["transport"])
        self.assertEqual(self.fetch("restaurant").status_code, 202)  # repetir não pesquisa de novo
        self.assertEqual(self.state()["offers_count"], after["offers_count"])
        self.assertEqual(UsageCounter.objects.get(action="search").count, 1)

    def test_edited_trip_needs_a_new_search(self):
        self.trip.destination = "Recife"
        self.trip.save()
        response = self.fetch("restaurant")
        self.assertEqual((response.status_code, response.json()["code"]), (409, "trip_changed"))

    def test_other_user_cannot_fetch(self):
        self.login(make_user("outra"))
        self.assertEqual(self.fetch("restaurant").status_code, 404)
