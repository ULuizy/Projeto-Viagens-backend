from datetime import time
from decimal import Decimal

from apps.itineraries.models import ItineraryItem
from apps.itineraries.services.alerts import build_alerts
from apps.itineraries.services.costs import cost_summary, itinerary_items
from apps.itineraries.services.editing import add_offer, move_item, remove_item, update_item
from apps.itineraries.services.generation import create_itinerary, generate_itinerary
from apps.itineraries.services.travel import DEFAULT_TRAVEL_MINUTES, travel_minutes
from apps.search.models import Offer, SearchJob
from common.testing import PASSWORD, APITestBase, make_trip, make_user


class GenerateItineraryTests(APITestBase):
    def setUp(self):
        super().setUp()
        self.trip = make_trip(make_user(), interests=["culture"])
        self.run_search(self.trip)

    def test_generates_one_day_per_date_with_transport_and_lodging(self):
        itinerary = generate_itinerary(self.trip)
        self.assertEqual(itinerary.days.count(), self.trip.days)
        items = itinerary_items(itinerary)
        directions = {i.offer.direction for i in items if i.offer.category == "transport"}
        self.assertEqual(directions, {"outbound", "return"})
        lodging = [i for i in items if i.offer.category == "accommodation"]
        self.assertEqual(len(lodging), 1)
        self.assertEqual(lodging[0].quantity, self.trip.nights)  # diária x noites, não diária como total

    def test_generated_itinerary_fits_budget_and_has_no_time_conflicts(self):
        itinerary = generate_itinerary(self.trip)
        self.assertFalse(cost_summary(itinerary).over_budget)
        alerts = build_alerts(itinerary)
        self.assertFalse([a for a in alerts if a["level"] == "danger"], alerts)
        self.assertTrue(any("DEMONSTRAÇÃO" in a["message"] for a in alerts))

    def test_tight_budget_skips_optional_activities(self):
        self.trip.budget = Decimal("1.00")
        self.trip.save()
        itinerary = generate_itinerary(self.trip)
        paid = [
            i for i in itinerary_items(itinerary)
            if i.offer.category in ("restaurant", "attraction") and (i.cost or 0) > 0
        ]
        self.assertEqual(paid, [])
        alerts = build_alerts(itinerary)
        self.assertTrue(any(a["level"] == "danger" and "orçamento" in a["message"] for a in alerts))

    def test_cost_summary_by_category_and_unknown_prices(self):
        itinerary = generate_itinerary(self.trip)
        summary = cost_summary(itinerary)
        self.assertEqual(set(summary.by_category), set(Offer.Category.values))
        self.assertEqual(summary.total, sum(summary.by_category.values()))
        self.assertEqual(summary.balance, self.trip.total_budget - summary.total)
        self.assertEqual(summary.per_person, (summary.total / 2).quantize(Decimal("0.01")))
        self.assertTrue(summary.is_complete)

        offer = self.trip.offers.filter(category="attraction", itinerary_items__isnull=True).first()
        Offer.objects.filter(pk=offer.pk).update(price=None)
        add_offer(itinerary.days.first(), Offer.objects.get(pk=offer.pk))
        updated = cost_summary(itinerary)
        self.assertEqual(updated.unknown_items, 1)
        self.assertEqual(updated.total, summary.total)  # desconhecido não vira zero no total...
        self.assertFalse(updated.is_complete)  # ...e o resumo informa que está incompleto

    def test_conflict_and_opening_hours_alerts(self):
        itinerary = create_itinerary(self.trip)
        day = itinerary.days.get(number=2)
        museum = self.trip.offers.get(title="Museu Exemplo de Arte")  # 10h-17h, 120 min
        market = self.trip.offers.get(title="Mercado Exemplo")
        add_offer(day, museum, start_time=time(9, 0))
        add_offer(day, market, start_time=time(10, 0))
        messages = " ".join(a["message"] for a in build_alerts(itinerary))
        self.assertIn("conflito de horário", messages)
        self.assertIn("abre às 10:00", messages)
        self.assertIn("Hospedagem não selecionada", messages)

    def test_travel_time_alert_uses_coordinates(self):
        itinerary = create_itinerary(self.trip)
        day = itinerary.days.get(number=2)
        a, b = self.trip.offers.filter(category="attraction", opens_at__isnull=True)[:2]
        Offer.objects.filter(pk=a.pk).update(latitude=Decimal("-22.9519"), longitude=Decimal("-43.2105"))
        Offer.objects.filter(pk=b.pk).update(latitude=Decimal("-22.9711"), longitude=Decimal("-43.1822"))
        a.refresh_from_db()
        b.refresh_from_db()
        needed = travel_minutes(a, b)
        self.assertGreater(needed, 10)
        add_offer(day, a, start_time=time(9, 0), end_time=time(10, 0))
        add_offer(day, b, start_time=time(10, 5))
        messages = " ".join(m["message"] for m in build_alerts(itinerary))
        self.assertIn("deslocamento estimado", messages)
        self.assertEqual(travel_minutes(a, None), DEFAULT_TRAVEL_MINUTES)

    def test_move_update_and_remove_items(self):
        itinerary = create_itinerary(self.trip)
        day1, day2 = itinerary.days.all()[:2]
        attractions = self.trip.offers.filter(category="attraction")
        a = add_offer(day1, attractions[0])
        b = add_offer(day1, attractions[1])
        move_item(b, "up")
        self.assertEqual(list(day1.items.values_list("pk", flat=True)), [b.pk, a.pk])
        update_item(a, day=day2, quantity=5)
        a.refresh_from_db()
        self.assertEqual((a.day, a.quantity), (day2, 5))
        remove_item(a)
        self.assertFalse(ItineraryItem.objects.filter(pk=a.pk).exists())

    def test_research_keeps_offers_used_in_itinerary(self):
        itinerary = generate_itinerary(self.trip)
        used = set(ItineraryItem.objects.filter(day__itinerary=itinerary).values_list("offer_id", flat=True))
        self.run_search(self.trip)
        self.assertEqual(set(Offer.objects.filter(pk__in=used).values_list("pk", flat=True)), used)

    def test_transport_uses_latest_transport_search_and_ignores_incomplete_times(self):
        old = generate_itinerary(self.trip)
        used = ItineraryItem.objects.filter(day__itinerary=old, offer__category="transport").values_list("offer_id", flat=True)
        self.run_search(self.trip, ["transport"])
        # Pesquisa de outra categoria não invalida a última pesquisa de transporte.
        self.run_search(self.trip, ["attraction"])
        latest = next(j for j in self.trip.search_jobs.all() if "transport" in j.categories)
        latest.offers.filter(category="transport", direction="outbound").update(arrival_at=None)
        generated = generate_itinerary(self.trip)
        transports = ItineraryItem.objects.filter(day__itinerary=generated, offer__category="transport")
        self.assertFalse(transports.filter(offer_id__in=used).exists())
        self.assertFalse(transports.filter(offer__direction="outbound").exists())
        self.assertTrue(transports.filter(offer__direction="return", offer__search_job=latest).exists())

    def test_failed_transport_search_does_not_reuse_previous_offers(self):
        SearchJob.objects.create(trip=self.trip, categories=["transport"], status=SearchJob.Status.FAILED)
        generated = generate_itinerary(self.trip)
        self.assertFalse(ItineraryItem.objects.filter(day__itinerary=generated, offer__category="transport").exists())

    def test_deleting_trip_removes_everything(self):
        generate_itinerary(self.trip)
        self.trip.delete()
        self.assertFalse(Offer.objects.exists())
        self.assertFalse(ItineraryItem.objects.exists())


class ItineraryApiTests(APITestBase):
    def setUp(self):
        super().setUp()
        self.user = self.login(make_user())
        self.other = make_user("bia")
        self.trip = make_trip(self.user)
        self.run_search(self.trip)

    def test_generate_retrieve_and_edit(self):
        url = f"/api/v1/trips/{self.trip.pk}/itineraries/"
        response = self.client.post(url, {"name": "Meu roteiro"}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(len(response.data["days"]), self.trip.days)
        self.assertEqual(set(response.data["summary"]["by_category"]), set(Offer.Category.values))
        self.assertEqual(self.client.get(url).data["count"], 1)

        itinerary_id = response.data["id"]
        detail = self.client.get(f"/api/v1/itineraries/{itinerary_id}/").data
        self.assertIn("balance", detail["summary"])
        item_id = detail["days"][1]["items"][0]["id"]
        patch = self.client.patch(f"/api/v1/itinerary-items/{item_id}/", {"start_time": "10:15"}, format="json")
        self.assertEqual(patch.status_code, 200, patch.data)
        move = self.client.post(f"/api/v1/itinerary-items/{item_id}/move/", {"direction": "down"}, format="json")
        self.assertEqual(move.status_code, 200)
        self.assertEqual(self.client.delete(f"/api/v1/itinerary-items/{item_id}/").status_code, 204)
        rename = self.client.patch(f"/api/v1/itineraries/{itinerary_id}/", {"name": "Férias"}, format="json")
        self.assertEqual(rename.data["name"], "Férias")
        self.assertEqual(self.client.delete(f"/api/v1/itineraries/{itinerary_id}/").status_code, 204)

    def test_add_item_validates_ownership(self):
        itinerary = create_itinerary(self.trip)
        day = itinerary.days.first()
        offer = self.trip.offers.first()
        url = f"/api/v1/itineraries/{itinerary.pk}/items/"
        ok = self.client.post(url, {"day": day.pk, "offer": offer.pk}, format="json")
        self.assertEqual(ok.status_code, 201, ok.data)

        other_trip = make_trip(self.other)
        self.run_search(other_trip, ["attraction"])
        foreign_offer = other_trip.offers.first()
        bad = self.client.post(url, {"day": day.pk, "offer": foreign_offer.pk}, format="json")
        self.assertEqual(bad.status_code, 400)
        self.assertIn("offer", bad.data["fields"])

        other_itinerary = create_itinerary(other_trip)
        self.assertEqual(self.client.get(f"/api/v1/itineraries/{other_itinerary.pk}/").status_code, 404)
        foreign_day = other_itinerary.days.first()
        bad = self.client.post(url, {"day": foreign_day.pk, "offer": offer.pk}, format="json")
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(
            self.client.post(f"/api/v1/itineraries/{other_itinerary.pk}/items/", {}, format="json").status_code, 404
        )

    def test_cannot_move_item_to_another_itinerary_day(self):
        first = generate_itinerary(self.trip)
        second = create_itinerary(self.trip)
        item = ItineraryItem.objects.filter(day__itinerary=first).first()
        response = self.client.patch(
            f"/api/v1/itinerary-items/{item.pk}/", {"day": second.days.first().pk}, format="json"
        )
        self.assertEqual(response.status_code, 400)

    def test_cannot_create_itinerary_for_other_users_trip(self):
        other_trip = make_trip(self.other)
        response = self.client.post(f"/api/v1/trips/{other_trip.pk}/itineraries/", {}, format="json")
        self.assertEqual(response.status_code, 404)


class MainFlowTests(APITestBase):
    """Fluxo principal pela API: cadastro → viagem → pesquisa → roteiro → edição."""

    def test_full_flow(self):
        register = self.client.post(
            "/api/v1/auth/register/", {"username": "ana", "email": "ana@example.com", "password": PASSWORD},
            format="json",
        )
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {register.data['access']}")
        trip = self.client.post(
            "/api/v1/trips/",
            {
                "origin": "Belo Horizonte", "destination": "Salvador", "start_date": "2027-05-01",
                "end_date": "2027-05-04", "travelers": 2, "budget": "8000", "budget_type": "total",
                "transport_preference": "plane", "accommodation_type": "pousada", "interests": ["beach"],
            },
            format="json",
        ).data
        with self.captureOnCommitCallbacks(execute=True):
            job = self.client.post(f"/api/v1/trips/{trip['id']}/search/", {}, format="json").data
        offers = self.client.get(f"/api/v1/search/{job['id']}/offers/", {"category": "accommodation"}).data
        self.assertTrue(offers["results"])
        self.assertTrue(all(o["data_kind"] == "demo" and o["kind"] == "pousada" for o in offers["results"]))

        itinerary = self.client.post(f"/api/v1/trips/{trip['id']}/itineraries/", {}, format="json").data
        last_day = itinerary["days"][-1]["id"]
        restaurant = self.client.get(f"/api/v1/search/{job['id']}/offers/", {"category": "restaurant"}).data
        added = self.client.post(
            f"/api/v1/itineraries/{itinerary['id']}/items/",
            {"day": last_day, "offer": restaurant["results"][0]["id"], "notes": "Reservar"},
            format="json",
        )
        self.assertEqual(added.status_code, 201, added.data)
        final = self.client.get(f"/api/v1/itineraries/{itinerary['id']}/").data
        self.assertGreater(Decimal(final["summary"]["total"]), 0)
        self.assertTrue(any(a["level"] == "info" for a in final["alerts"]))
