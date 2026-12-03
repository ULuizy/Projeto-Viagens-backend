import json

from django.test import override_settings

from apps.itineraries.models import ItineraryItem
from apps.itineraries.services.generation import generate_itinerary
from common.testing import APITestBase, make_trip, make_user


@override_settings(FRONTEND_URL="https://app.example")
class SharingTests(APITestBase):
    def setUp(self):
        super().setUp()
        self.user = make_user("zq_unico_9")
        self.trip = make_trip(self.user, origin="Cidade Secreta")
        self.run_search(self.trip)
        self.itinerary = generate_itinerary(self.trip)
        ItineraryItem.objects.update(notes="anotação particular")
        self.url = f"/api/v1/itineraries/{self.itinerary.pk}/share/"
        self.login(self.user)

    def token(self):
        return self.client.post(self.url).json()["share_url"].rsplit("/", 1)[1]

    def test_public_view_hides_personal_data_and_can_be_revoked(self):
        token = self.token()
        self.assertEqual(self.token(), token)  # o mesmo link até ser desativado
        self.client.force_authenticate(None)
        response = self.client.get(f"/api/v1/shared/{token}/")
        self.assertEqual(response.status_code, 200)
        text = json.dumps(response.json(), ensure_ascii=False)
        for secret in (self.user.username, self.user.email, "Cidade Secreta", "anotação particular", "budget", "booking"):
            self.assertNotIn(secret, text)
        self.assertEqual(response["X-Robots-Tag"], "noindex")
        self.login(self.user)
        self.assertEqual(self.client.delete(self.url).status_code, 204)
        self.assertEqual(self.client.get(f"/api/v1/shared/{token}/").status_code, 404)

    def test_other_user_cannot_share(self):
        self.login(make_user("outra"))
        self.assertEqual(self.client.post(self.url).status_code, 404)
