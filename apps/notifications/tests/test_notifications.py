from django.test import override_settings

from apps.notifications.models import Notification
from apps.search.providers.base import BaseProvider, ProviderError
from common.testing import APITestBase, make_trip, make_user


class BrokenProvider(BaseProvider):
    name = "broken"
    label = "Fonte quebrada"
    categories = ("attraction",)

    def search(self, query, categories, timeout):
        raise ProviderError("sem credenciais")


class NotificationTests(APITestBase):
    def setUp(self):
        super().setUp()
        self.user = self.login(make_user())
        self.trip = make_trip(self.user)

    def test_search_completion_creates_notification_and_mark_read(self):
        job = self.run_search(self.trip)
        data = self.client.get("/api/v1/notifications/").data
        self.assertEqual(data["unread_count"], 1)
        note = data["results"][0]
        self.assertEqual(note["kind"], "search_completed")
        self.assertIn(str(job.offers_count), note["body"])
        self.assertEqual(note["link"], f"/viagens/{self.trip.pk}/pesquisa?pesquisa={job.pk}")
        self.assertEqual(self.client.post("/api/v1/notifications/read/").status_code, 204)
        self.assertEqual(self.client.get("/api/v1/notifications/").data["unread_count"], 0)

    @override_settings(SEARCH_PROVIDERS=["apps.notifications.tests.test_notifications.BrokenProvider"])
    def test_failed_search_notifies_failure(self):
        self.run_search(self.trip, ["attraction"])
        self.assertEqual(Notification.objects.get().kind, "search_failed")

    def test_only_own_notifications(self):
        other = make_trip(make_user("bia"))
        self.run_search(other, ["attraction"])
        self.assertEqual(self.client.get("/api/v1/notifications/").data["unread_count"], 0)
