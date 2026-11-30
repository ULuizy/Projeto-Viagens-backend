from decimal import Decimal

from django.test import TestCase

from apps.trips.models import Trip
from common.testing import APITestBase, make_trip, make_user


class TripModelTests(TestCase):
    def test_budget_total_and_per_person(self):
        trip = make_trip(make_user(), budget=Decimal("1000"), budget_type=Trip.BudgetType.PER_PERSON, travelers=3)
        self.assertEqual(trip.total_budget, Decimal("3000"))
        self.assertEqual(trip.budget_per_person, Decimal("1000.00"))
        self.assertEqual(trip.nights, 3)
        self.assertEqual(trip.days, 4)


class TripApiTests(APITestBase):
    url = "/api/v1/trips/"

    def setUp(self):
        super().setUp()
        self.user = self.login(make_user())
        self.other = make_user("bia")

    def payload(self, **kwargs):
        data = {
            "origin": "São Paulo",
            "destination": "Salvador",
            "start_date": "2027-02-01",
            "end_date": "2027-02-05",
            "travelers": 2,
            "budget": "5000.00",
            "budget_type": "total",
            "transport_preference": "plane",
            "accommodation_type": "pousada",
            "interests": ["beach", "culture"],
        }
        data.update(kwargs)
        return data

    def test_create_and_list_only_own_trips(self):
        make_trip(self.other)
        response = self.client.post(self.url, self.payload(), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["total_budget"], "5000.00")
        listing = self.client.get(self.url)
        self.assertEqual(listing.data["count"], 1)

    def test_update_and_delete(self):
        trip = make_trip(self.user)
        response = self.client.patch(f"{self.url}{trip.pk}/", {"travelers": 4}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["travelers"], 4)
        self.assertEqual(self.client.delete(f"{self.url}{trip.pk}/").status_code, 204)

    def test_rejects_invalid_dates_and_interests(self):
        response = self.client.post(self.url, self.payload(end_date="2027-01-01"), format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("end_date", response.data["fields"])
        response = self.client.post(self.url, self.payload(interests=["invalid"]), format="json")
        self.assertEqual(response.status_code, 400)

    def test_rejects_same_origin_and_destination(self):
        response = self.client.post(self.url, self.payload(destination="são paulo"), format="json")
        self.assertEqual(response.status_code, 400)

    def test_cannot_access_other_users_trip(self):
        trip = make_trip(self.other)
        self.assertEqual(self.client.get(f"{self.url}{trip.pk}/").status_code, 404)
        self.assertEqual(self.client.delete(f"{self.url}{trip.pk}/").status_code, 404)

    def test_requires_authentication(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(self.url).status_code, 401)
