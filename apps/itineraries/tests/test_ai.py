import json
from unittest import mock

from django.test import override_settings

from apps.itineraries.models import ItineraryItem
from apps.itineraries.services.generation import generate_itinerary
from common.testing import APITestBase, make_trip, make_user

OPENAI = "apps.search.services.http.request_json"


def completion(payload):
    return {"choices": [{"message": {"content": json.dumps(payload)}}]}


@override_settings(OPENAI_API_KEY="test-key")
class AiSuggestionsTests(APITestBase):
    def setUp(self):
        super().setUp()
        self.user = make_user("zq_unico_7")
        self.trip = make_trip(self.user, interests=["culture"])
        self.run_search(self.trip)
        self.itinerary = generate_itinerary(self.trip)
        self.url = f"/api/v1/itineraries/{self.itinerary.pk}/ai-suggestions/"
        self.login(self.user)

    def test_returns_validated_suggestions_without_changing_the_itinerary(self):
        before = list(ItineraryItem.objects.values_list("id", "position", "start_time"))
        item = ItineraryItem.objects.first()
        raw = {
            "summary": "Roteiro equilibrado.",
            "suggestions": [
                {"type": "timing", "day": 1, "item_id": item.id, "title": "Saia mais cedo", "reason": "Evita fila."},
                {"type": "invented", "day": 99, "item_id": 999999, "title": "Ideia", "reason": "x"},
                {"type": "tip", "title": "", "reason": "sem título é descartada"},
                "lixo",
            ],
            "questions": ["Prefere praia ou museus?"],
        }
        with mock.patch(OPENAI, return_value=completion(raw)) as call:
            response = self.client.post(self.url, {"message": "quero algo tranquilo"}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        self.assertEqual(len(data["suggestions"]), 2)
        self.assertEqual(data["suggestions"][0]["item_id"], item.id)
        # Dia e item inexistentes e tipo desconhecido são normalizados.
        self.assertEqual((data["suggestions"][1]["type"], data["suggestions"][1]["day"], data["suggestions"][1]["item_id"]), ("tip", None, None))
        self.assertTrue(data["disclaimer"])
        self.assertEqual(before, list(ItineraryItem.objects.values_list("id", "position", "start_time")))
        # Nada que identifique o usuário vai para a OpenAI, e a chave só vai no cabeçalho.
        sent = json.dumps(call.call_args.kwargs["json"], ensure_ascii=False)
        self.assertNotIn(self.user.email, sent)
        self.assertNotIn(self.user.username, sent)
        self.assertIn("Bearer test-key", call.call_args.kwargs["headers"]["Authorization"])
        self.assertIn("quero algo tranquilo", sent)

    def test_unknown_price_is_sent_as_unknown_not_zero(self):
        item = ItineraryItem.objects.select_related("offer").first()
        item.offer.price = None
        item.offer.save()
        with mock.patch(OPENAI, return_value=completion({"summary": "", "suggestions": []})) as call:
            self.client.post(self.url, {}, format="json")
        context = json.loads(call.call_args.kwargs["json"]["messages"][1]["content"].split("\npedido")[0].removeprefix("dados: "))
        entry = next(e for d in context["days"] for e in d["items"] if e["item_id"] == item.id)
        self.assertIsNone(entry["cost"])
        self.assertFalse(entry["price_known"])

    @override_settings(OPENAI_API_KEY="")
    def test_without_key_the_feature_is_unavailable(self):
        response = self.client.post(self.url, {}, format="json")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "ai_unavailable")

    def test_openai_failure_returns_502(self):
        from apps.search.providers.base import ProviderError

        with mock.patch(OPENAI, side_effect=ProviderError("falha")):
            response = self.client.post(self.url, {}, format="json")
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["code"], "ai_failed")

    def test_invalid_model_output_returns_502(self):
        with mock.patch(OPENAI, return_value={"choices": [{"message": {"content": "não é json"}}]}):
            self.assertEqual(self.client.post(self.url, {}, format="json").status_code, 502)

    def test_other_users_cannot_use_the_itinerary(self):
        self.login(make_user("outra"))
        with mock.patch(OPENAI) as call:
            self.assertEqual(self.client.post(self.url, {}, format="json").status_code, 404)
        call.assert_not_called()

    def test_requires_authentication(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.post(self.url, {}, format="json").status_code, 401)

    def test_message_is_limited(self):
        self.assertEqual(self.client.post(self.url, {"message": "x" * 501}, format="json").status_code, 400)

    def test_actions_are_validated_and_described_by_the_server(self):
        item = ItineraryItem.objects.select_related("offer", "day").first()
        raw = {"summary": "", "suggestions": [
            {"type": "timing", "title": "a", "action": {"kind": "reschedule", "item_id": item.id, "start": "07:15"}},
            {"type": "tip", "title": "b", "action": {"kind": "remove", "item_id": item.id}},
            {"type": "tip", "title": "c", "action": {"kind": "add", "offer_id": 999999, "day": 1}},
            {"type": "tip", "title": "d", "action": {"kind": "reschedule", "item_id": item.id, "start": "99:99"}},
        ]}
        with mock.patch(OPENAI, return_value=completion(raw)):
            suggestions = self.client.post(self.url, {}, format="json").json()["suggestions"]
        move, remove, invented, bad_time = [s["action"] for s in suggestions]
        self.assertEqual((move["start_time"], move["item_id"]), ("07:15", item.id))
        self.assertIn(item.offer.title, remove["description"])
        self.assertIsNone(invented)
        self.assertIsNone(bad_time)
