"""Login com Google: validação do token, nonce, vínculo de contas (chaves geradas no teste; HTTP simulado)."""

import json
import time
from unittest import mock

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from django.test import override_settings
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken

from apps.accounts.models import SocialAccount, User
from apps.search.tests.test_providers import HTTP, FakeResponse, router
from common.testing import PASSWORD, APITestBase, make_user

CLIENT = "123.apps.googleusercontent.com"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
JWK = {**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key())), "kid": "k1"}
KEYS = {"googleapis.com/oauth2/v3/certs": FakeResponse(payload={"keys": [JWK]})}
NATIVE = {"HTTP_X_CLIENT_PLATFORM": "native"}


def token(nonce, key=KEY, **claims):
    now = int(time.time())
    data = {"iss": "https://accounts.google.com", "aud": CLIENT, "sub": "g-1", "iat": now, "exp": now + 600,
            "email": "Maria@Gmail.com", "email_verified": True, "nonce": nonce, **claims}
    return jwt.encode(data, key, algorithm="RS256", headers={"kid": "k1"})


@override_settings(GOOGLE_OAUTH_CLIENT_IDS=[CLIENT], PROVIDER_DAILY_LIMITS={})
class GoogleBase(APITestBase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch(HTTP, router(KEYS))
        patcher.start()
        self.addCleanup(patcher.stop)

    def nonce(self, **headers):
        return self.client.post("/api/v1/auth/google/nonce/", **headers).data["nonce"]

    def login(self, nonce=None, headers=None, **claims):
        nonce = nonce or self.nonce()
        return self.client.post("/api/v1/auth/google/", {"credential": token(nonce, **claims), "nonce": nonce},
                                format="json", **(headers or {}))


class GoogleSignInTests(GoogleBase):
    def test_first_login_creates_an_account_without_password_and_the_next_one_reuses_it(self):
        created = self.login()
        self.assertEqual(created.status_code, 201, created.data)
        self.assertTrue(created.cookies["refresh_token"]["httponly"])
        self.assertNotIn("refresh", created.data)
        user = User.objects.get()
        self.assertEqual((user.email, user.has_usable_password(), user.username), ("maria@gmail.com", False, "maria"))
        self.assertEqual((created.data["user"]["google_email"], created.data["user"]["has_password"]), ("maria@gmail.com", False))
        again = self.login(email="outro@gmail.com")  # a identidade é o `sub`, não o e-mail
        self.assertEqual((again.status_code, again.data["user"]["id"], User.objects.count()), (200, user.id, 1))

    def test_no_refresh_token_is_stored_readable_nor_cacheable(self):
        response = self.login()
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(list(OutstandingToken.objects.values_list("token", flat=True)), [""])
        old = response.cookies["refresh_token"].value
        self.assertEqual(self.client.post("/api/v1/auth/refresh/").status_code, 200)  # sessão segue funcionando
        self.client.cookies["refresh_token"] = old
        self.assertEqual(self.client.post("/api/v1/auth/refresh/").status_code, 401)  # e a revogação também
        self.assertEqual(set(OutstandingToken.objects.values_list("token", flat=True)), {""})

    def test_refusals_are_logged_without_the_token(self):
        nonce = self.nonce()
        credential = token(nonce, OTHER_KEY)
        with self.assertLogs("apps.accounts.google", "WARNING") as logs:
            self.client.post("/api/v1/auth/google/", {"credential": credential, "nonce": nonce}, format="json")
        self.assertNotIn(credential.split(".")[1], " ".join(logs.output))

    def test_native_app_receives_the_refresh_token_in_the_body(self):
        nonce = self.nonce(**NATIVE)
        response = self.login(nonce, NATIVE)
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIn("refresh", response.data)

    def test_forged_or_wrong_tokens_are_refused(self):
        cases = {
            "assinatura": {"key": OTHER_KEY}, "destinatário": {"aud": "outro-app"}, "emissor": {"iss": "https://evil.test"},
            "expirado": {"exp": int(time.time()) - 60}, "nonce": {"nonce": "diferente"}, "e-mail": {"email_verified": False},
        }
        for name, claims in cases.items():
            with self.subTest(name):
                nonce = self.nonce()
                credential = token(claims.pop("nonce", nonce), claims.pop("key", KEY), **claims)
                response = self.client.post("/api/v1/auth/google/", {"credential": credential, "nonce": nonce}, format="json")
                self.assertEqual((response.status_code, response.data["code"]), (400, "google_invalid"))
        self.assertEqual(User.objects.count(), 0)

    def test_a_nonce_works_only_once(self):
        nonce = self.nonce()
        self.assertEqual(self.login(nonce).status_code, 201)
        self.client.cookies["google_nonce"] = nonce
        self.assertEqual(self.login(nonce).status_code, 400)

    def test_a_token_is_useless_in_another_browser_or_origin(self):
        nonce = self.nonce()
        self.client.cookies.clear()
        self.assertEqual(self.login(nonce).status_code, 400)
        self.assertEqual(self.login(headers={"HTTP_ORIGIN": "https://evil.test"}).status_code, 403)
        self.assertEqual(User.objects.count(), 0)

    def test_an_existing_account_is_never_taken_over_by_matching_email(self):
        make_user("maria")
        User.objects.update(email="maria@gmail.com")
        response = self.login()
        self.assertEqual((response.status_code, response.data["code"]), (409, "account_exists"))
        self.assertFalse(SocialAccount.objects.exists())

    def test_inactive_accounts_stay_out(self):
        self.login()
        User.objects.update(is_active=False)
        self.assertEqual(self.login().status_code, 400)

    @override_settings(GOOGLE_OAUTH_CLIENT_IDS=[])
    def test_disabled_without_client_id(self):
        self.assertEqual(self.client.post("/api/v1/auth/google/nonce/").status_code, 503)


class GoogleConnectTests(GoogleBase):
    def setUp(self):
        super().setUp()
        self.user = make_user()
        self.client.force_authenticate(self.user)

    def connect(self, password=PASSWORD, **claims):
        nonce = self.nonce()
        body = {"credential": token(nonce, **claims), "nonce": nonce, "password": password}
        return self.client.post("/api/v1/auth/google/connect/", body, format="json")

    def test_connecting_requires_the_password_and_then_google_logs_in(self):
        self.assertEqual(self.connect("errada").status_code, 400)
        self.assertEqual(self.connect().data["google_email"], "maria@gmail.com")
        self.client.force_authenticate(None)
        self.assertEqual(self.login().data["user"]["id"], self.user.id)

    def test_one_google_account_belongs_to_one_user(self):
        self.connect()
        self.client.force_authenticate(make_user("bia"))
        self.assertEqual(self.connect().data["code"], "google_in_use")

    def test_disconnect_requires_the_password(self):
        self.connect()
        url = "/api/v1/auth/google/disconnect/"
        self.assertEqual(self.client.post(url, {"password": "errada"}, format="json").status_code, 400)
        self.assertIsNone(self.client.post(url, {"password": PASSWORD}, format="json").data["google_email"])

    def test_google_only_accounts_cannot_lock_themselves_out(self):
        self.user.set_unusable_password()
        self.user.save()
        response = self.client.post("/api/v1/auth/google/disconnect/", {"password": "x"}, format="json")
        self.assertEqual(response.status_code, 400)
