import re

from django.core import mail
from django.test import override_settings

from apps.accounts.models import User
from common.testing import PASSWORD, APITestBase, make_trip, make_user

NEW = "Outra-s3nha-forte!"


@override_settings(EMAIL_ENABLED=True, FRONTEND_URL="https://app.example")
class PasswordAndEmailTests(APITestBase):
    def link(self):
        return re.search(r"https://app\.example/\S+", mail.outbox[-1].body).group()

    def reset_fields(self):
        return dict(p.split("=", 1) for p in self.link().split("#")[1].split("&"))

    def post(self, path, body):
        return self.client.post(f"/api/v1/auth/{path}/", body, format="json")

    def test_reset_works_once_ends_sessions_and_verifies_email(self):
        user = make_user("ana")
        login = self.post("login", {"username": "ana", "password": PASSWORD})
        self.assertEqual(self.post("password/forgot", {"email": "ANA@example.com"}).status_code, 200)
        body = {**self.reset_fields(), "password": NEW}
        self.assertEqual(self.post("password/reset", body).status_code, 204)
        user.refresh_from_db()
        self.assertTrue(user.check_password(NEW))
        self.assertIsNotNone(user.email_verified_at)
        self.client.cookies = login.cookies
        self.assertEqual(self.post("refresh", {}).status_code, 401)
        again = self.post("password/reset", body)
        self.assertEqual((again.status_code, again.json()["code"]), (400, "invalid_link"))

    def test_unknown_email_gets_the_same_answer_and_no_message(self):
        make_user("ana")
        known = self.post("password/forgot", {"email": "ana@example.com"})
        unknown = self.post("password/forgot", {"email": "ninguem@example.com"})
        self.assertEqual(known.json(), unknown.json())
        self.assertEqual(len(mail.outbox), 1)

    def test_weak_password_is_refused(self):
        make_user("ana")
        self.post("password/forgot", {"email": "ana@example.com"})
        response = self.post("password/reset", {**self.reset_fields(), "password": "123"})
        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.json()["fields"])

    def test_register_sends_verification_link(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.post("register", {"username": "bia", "email": "bia@example.com", "password": NEW}).status_code, 201)
        token = self.link().split("#token=")[1]
        self.assertEqual(self.post("email/verify", {"token": token + "x"}).status_code, 400)
        self.assertEqual(self.post("email/verify", {"token": token}).status_code, 204)
        self.assertIsNotNone(User.objects.get(username="bia").email_verified_at)

    @override_settings(EMAIL_ENABLED=False)
    def test_without_email_service_it_says_unavailable(self):
        self.assertEqual(self.post("password/forgot", {"email": "ana@example.com"}).status_code, 503)

    @override_settings(EMAIL_VERIFICATION_REQUIRED=True)
    def test_search_can_require_verified_email(self):
        user = self.login(make_user("ana"))
        trip = make_trip(user)
        response = self.client.post(f"/api/v1/trips/{trip.pk}/search/", {}, format="json")
        self.assertEqual((response.status_code, response.json()["code"]), (403, "email_not_verified"))
