from apps.favorites.models import Favorite
from apps.search.models import Offer
from common.testing import APITestBase, make_trip, make_user


class FavoriteApiTests(APITestBase):
    def setUp(self):
        super().setUp()
        self.user = self.login(make_user())
        self.trip = make_trip(self.user)
        self.run_search(self.trip)
        self.offer = self.trip.offers.filter(category="accommodation").first()

    def test_add_list_ids_and_remove(self):
        created = self.client.post("/api/v1/favorites/", {"offer": self.offer.pk}, format="json")
        self.assertEqual(created.status_code, 201, created.data)
        again = self.client.post("/api/v1/favorites/", {"offer": self.offer.pk}, format="json")
        self.assertEqual(again.status_code, 200)  # idempotente
        listing = self.client.get("/api/v1/favorites/").data
        self.assertEqual(listing["count"], 1)
        self.assertEqual(listing["results"][0]["trip"]["destination"], self.trip.destination)
        self.assertEqual(self.client.get("/api/v1/favorites/ids/").data["offer_ids"], [self.offer.pk])
        self.assertEqual(self.client.delete(f"/api/v1/favorites/{self.offer.pk}/").status_code, 204)
        self.assertFalse(Favorite.objects.exists())

    def test_cannot_favorite_other_users_offer(self):
        other_trip = make_trip(make_user("bia"))
        self.run_search(other_trip, ["attraction"])
        response = self.client.post("/api/v1/favorites/", {"offer": other_trip.offers.first().pk}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_favorited_offer_survives_new_search(self):
        self.client.post("/api/v1/favorites/", {"offer": self.offer.pk}, format="json")
        self.run_search(self.trip)
        self.assertTrue(Offer.objects.filter(pk=self.offer.pk).exists())

    def test_requires_authentication(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get("/api/v1/favorites/").status_code, 401)
