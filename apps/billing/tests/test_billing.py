"""Cobrança com o Stripe simulado: nenhuma chamada externa é feita."""

import hashlib
import hmac
import json
import time
from unittest import mock

from django.test import override_settings

from apps.accounts.models import User
from apps.billing.models import BillingCustomer, Payment, StripeEvent, Subscription
from apps.notifications.models import Notification
from common.testing import PASSWORD, APITestBase, make_user

HTTP = "apps.search.services.http.requests.request"
SECRET = "whsec_teste"
DAY = 86400


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.payload, self.status_code, self.headers = payload, status_code, {}

    def json(self):
        return self.payload


class FakeStripe:
    def __init__(self):
        self.calls, self.sessions, self.subscriptions = [], {}, {}
        self.refuse = None

    def __call__(self, method, url, data=None, params=None, headers=None, **kwargs):
        path = url.split("api.stripe.com")[1]
        self.calls.append((method, path, data or {}, headers or {}))
        if self.refuse and self.refuse in path:
            return FakeResponse({"error": {"type": "invalid_request_error", "code": "x"}}, 400)
        if path == "/v1/customers":
            return FakeResponse({"id": "cus_1"})
        if path == "/v1/checkout/sessions":
            sid = f"cs_{len(self.sessions) + 1}"
            self.sessions[sid] = {
                "id": sid, "url": f"https://checkout.stripe.test/{sid}", "status": "open", "payment_status": "unpaid",
                "currency": data["line_items[0][price_data][currency]"],
                "amount_total": data["line_items[0][price_data][unit_amount]"],
                "payment_intent": f"pi_{sid}" if data["mode"] == "payment" else None, "subscription": None,
            }
            return FakeResponse(self.sessions[sid])
        if path.endswith("/expire"):
            return FakeResponse({})
        if path.startswith("/v1/checkout/sessions/"):
            return FakeResponse(self.sessions[path.rsplit("/", 1)[1]])
        if path.startswith("/v1/subscriptions/"):
            sid = path.rsplit("/", 1)[1]
            return FakeResponse(self.subscriptions.get(sid, {}))
        if path == "/v1/billing_portal/sessions":
            return FakeResponse({"url": "https://billing.stripe.test/p"})
        raise AssertionError(path)

    def pay(self, sid):
        self.sessions[sid].update(status="complete", payment_status="paid")

    def subscribe(self, sid, status="active", start=None, days=30):
        start = int(start or time.time())
        self.subscriptions["sub_1"] = {
            "id": "sub_1", "customer": "cus_1", "status": status, "cancel_at_period_end": False, "livemode": False,
            "items": {"data": [{"current_period_start": start, "current_period_end": start + days * DAY,
                                "price": {"currency": "brl", "unit_amount": 24900}}]},
        }
        if sid:
            self.sessions[sid].update(status="complete", payment_status="paid", subscription="sub_1")


@override_settings(
    STRIPE_SECRET_KEY="sk_test_x", STRIPE_WEBHOOK_SECRETS=[SECRET], FRONTEND_URL="https://app.example",
    BILLING_CURRENCIES=["brl", "usd", "eur"], BILLING_GRACE_DAYS=3, PROVIDER_DAILY_LIMITS={}, PROVIDER_AUTH_BLOCK_SECONDS=0,
    PLAN_PRICES={"pass": {"brl": 2990, "usd": 599, "eur": 549}, "agency": {"brl": 24900}},
    PLAN_LIMITS={"free": {"search": 3}, "pass": {"search": 1}, "agency": {"search": 80}},
)
class BillingTests(APITestBase):
    def setUp(self):
        super().setUp()
        self.user = self.login(make_user())
        self.stripe = FakeStripe()
        patcher = mock.patch(HTTP, self.stripe)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.events = 0

    def checkout(self, plan="pass", currency="brl", **headers):
        return self.client.post("/api/v1/billing/checkout/", {"plan": plan, "currency": currency}, format="json", **headers)

    def webhook(self, kind, obj, event_id=None, secret=SECRET, age=0):
        self.events += 1
        body = json.dumps({"id": event_id or f"evt_{self.events}", "type": kind, "livemode": False, "data": {"object": obj}}).encode()
        stamp = int(time.time()) - age
        signature = hmac.new(secret.encode(), f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()
        return self.client.generic(
            "POST", "/api/v1/billing/webhook/", body, content_type="application/json",
            HTTP_STRIPE_SIGNATURE=f"t={stamp},v1={signature}",
        )

    def reload(self):
        self.user.refresh_from_db()
        return self.user

    def buy_pass(self):
        self.assertEqual(self.checkout().status_code, 200)
        sid = list(self.stripe.sessions)[-1]
        self.stripe.pay(sid)
        self.assertEqual(self.webhook("checkout.session.completed", {"id": sid}).status_code, 200)
        return sid

    def test_checkout_sends_our_price_and_reuses_the_open_page(self):
        first = self.checkout(currency="usd").json()["url"]
        self.assertEqual(self.checkout(currency="usd").json()["url"], first)
        created = [c for c in self.stripe.calls if c[1] == "/v1/checkout/sessions"]
        self.assertEqual(len(created), 1)
        _, _, data, headers = created[0]
        self.assertEqual((data["mode"], data["line_items[0][price_data][unit_amount]"]), ("payment", 599))
        self.assertNotIn("payment_method_types[0]", data)
        self.assertIn("{CHECKOUT_SESSION_ID}", data["success_url"])
        self.assertTrue(headers["Idempotency-Key"])
        self.assertEqual(self.reload().plan, "free")  # abrir a página não libera nada

    def test_unsold_currency_and_native_app_are_refused(self):
        self.assertEqual(self.checkout("agency", "usd").status_code, 400)
        self.assertEqual(self.checkout(HTTP_X_CLIENT_PLATFORM="native").status_code, 403)

    def test_paid_pass_is_granted_once_even_if_events_repeat(self):
        sid = self.buy_pass()
        user = self.reload()
        self.assertEqual((user.plan, user.plan_source), ("pass", "stripe"))
        ends = user.plan_expires_at
        self.webhook("checkout.session.completed", {"id": sid}, event_id="evt_1")
        self.webhook("checkout.session.completed", {"id": sid})
        self.assertEqual(self.reload().plan_expires_at, ends)
        self.assertEqual(Notification.objects.filter(kind="billing").count(), 1)
        self.assertEqual(self.checkout().json()["code"], "pass_active")

    def test_delayed_payment_waits_and_return_page_confirms_without_webhook(self):
        self.checkout()
        self.stripe.sessions["cs_1"].update(status="complete")
        self.webhook("checkout.session.completed", {"id": "cs_1"})
        self.assertEqual(self.reload().plan, "free")
        self.stripe.pay("cs_1")
        confirmed = self.client.post("/api/v1/billing/confirm/", {"session_id": "cs_1"}, format="json").json()
        self.assertEqual((confirmed["status"], self.reload().plan), ("paid", "pass"))
        self.login(make_user("outra"))
        self.assertEqual(self.client.post("/api/v1/billing/confirm/", {"session_id": "cs_1"}, format="json").status_code, 404)

    def test_a_different_amount_is_not_granted(self):
        self.checkout()
        self.stripe.pay("cs_1")
        self.stripe.sessions["cs_1"]["amount_total"] = 1
        self.webhook("checkout.session.completed", {"id": "cs_1"})
        self.assertEqual(self.reload().plan, "free")

    def test_full_refund_and_dispute_remove_access(self):
        sid = self.buy_pass()
        self.webhook("charge.refunded", {"payment_intent": f"pi_{sid}", "refunded": False})
        self.assertEqual(self.reload().plan, "pass")
        self.webhook("charge.dispute.created", {"payment_intent": f"pi_{sid}"})
        self.assertEqual(self.reload().plan, "free")
        self.webhook("charge.dispute.closed", {"payment_intent": f"pi_{sid}", "status": "won"})
        self.assertEqual(self.reload().plan, "pass")
        self.webhook("charge.refunded", {"payment_intent": f"pi_{sid}", "refunded": True})
        self.assertEqual(self.reload().plan, "free")

    def test_exhausted_pass_can_be_bought_again_with_a_fresh_quota(self):
        from apps.search.services import usage

        self.buy_pass()
        usage.consume(self.reload(), "search")
        self.buy_pass()
        self.assertEqual(usage.plan_status(self.reload())["items"][0]["used"], 0)

    def test_subscription_lifecycle(self):
        self.checkout("agency")
        self.stripe.subscribe("cs_1")
        self.webhook("checkout.session.completed", {"id": "cs_1"})
        self.assertEqual(self.reload().plan, "agency")
        self.assertEqual(self.checkout("agency").json()["code"], "subscription_active")
        invoice = {"id": "in_2", "currency": "brl", "amount_paid": 24900, "billing_reason": "subscription_cycle",
                   "parent": {"type": "subscription_details", "subscription_details": {"subscription": "sub_1"}}}
        self.webhook("invoice.paid", invoice)
        self.assertEqual(Payment.objects.filter(status="paid").count(), 2)
        self.stripe.subscribe(None, status="past_due", start=time.time() - 10 * DAY)
        self.webhook("invoice.payment_failed", invoice)
        self.assertEqual(self.reload().active_plan, "free")  # passou da tolerância
        self.stripe.subscribe(None, status="active")
        self.webhook("customer.subscription.updated", {"id": "sub_1"})
        self.assertEqual(self.reload().active_plan, "agency")
        self.stripe.subscribe(None, status="canceled")
        self.webhook("customer.subscription.deleted", {"id": "sub_1"})
        self.assertEqual(self.reload().plan, "free")

    def test_plan_given_in_the_admin_survives_unrelated_events(self):
        self.user.plan = User.Plan.AGENCY
        self.user.save()
        BillingCustomer.objects.create(user=self.user, stripe_id="cus_1")
        self.stripe.subscribe(None, status="canceled")
        self.webhook("customer.subscription.deleted", {"id": "sub_1"})
        self.assertEqual(self.reload().plan, "agency")

    def test_webhook_requires_a_valid_and_recent_signature(self):
        obj = {"id": "cs_1"}
        self.assertEqual(self.webhook("checkout.session.expired", obj, secret="outro").status_code, 400)
        self.assertEqual(self.webhook("checkout.session.expired", obj, age=3600).status_code, 400)
        self.assertEqual(StripeEvent.objects.count(), 0)

    def test_failed_processing_is_not_marked_as_done(self):
        self.checkout()
        self.stripe.refuse = "/v1/checkout/sessions/cs_1"
        self.assertEqual(self.webhook("checkout.session.completed", {"id": "cs_1"}).status_code, 502)
        self.assertEqual(StripeEvent.objects.count(), 0)

    @override_settings(STRIPE_SECRET_KEY="sk_live_x", STRIPE_ALLOW_LIVE=False)
    def test_live_key_is_refused_unless_explicitly_allowed(self):
        self.assertEqual(self.checkout().status_code, 503)
        self.assertEqual(self.stripe.calls, [])

    def test_deleting_the_account_cancels_the_subscription_and_keeps_payments(self):
        self.checkout("agency")
        self.stripe.subscribe("cs_1")
        self.webhook("checkout.session.completed", {"id": "cs_1"})
        self.stripe.refuse = "/v1/subscriptions/"
        self.client.post("/api/v1/auth/login/", {"username": "ana", "password": PASSWORD}, format="json")
        self.assertEqual(self.client.delete("/api/v1/auth/me/").status_code, 502)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())
        self.stripe.refuse = None
        self.assertEqual(self.client.delete("/api/v1/auth/me/").status_code, 204)
        self.assertIn("DELETE", [c[0] for c in self.stripe.calls])
        self.assertEqual((Subscription.objects.count(), Payment.objects.get().user), (0, None))

    def test_overview_and_portal(self):
        self.assertEqual(self.client.post("/api/v1/billing/portal/").json()["code"], "no_customer")
        self.buy_pass()
        data = self.client.get("/api/v1/billing/").json()
        self.assertEqual((data["test_mode"], data["can_manage"], data["payments"][0]["amount"]), (True, True, "29.90"))
        self.assertEqual(self.client.post("/api/v1/billing/portal/").json()["url"], "https://billing.stripe.test/p")
        public = self.client.get("/api/v1/plans/").json()["billing"]
        self.assertIn({"plan": "pass", "currency": "eur", "amount": "5.49"}, public["prices"])
