from django.test import override_settings

from apps.accounts.models import User
from common.testing import PASSWORD, APITestBase, make_user

REFRESH = "refresh_token"


class AuthFlowTests(APITestBase):
    def register(self, **kwargs):
        data = {"username": "ana", "email": "Ana@Example.com", "password": PASSWORD, **kwargs}
        return self.client.post("/api/v1/auth/register/", data, format="json")

    def test_register_returns_access_and_sets_httponly_refresh_cookie(self):
        response = self.register()
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIn("access", response.data)
        self.assertEqual(response.data["user"]["email"], "ana@example.com")
        cookie = response.cookies[REFRESH]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["path"], "/api/v1/auth/")
        self.assertNotIn("refresh", response.data)  # refresh nunca vai no corpo

    def test_duplicate_email_and_weak_password_use_standard_error_format(self):
        make_user("bia")
        response = self.register(email="BIA@example.com")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["code"], "validation_error")
        self.assertIn("email", response.data["fields"])
        response = self.register(username="carla", email="c@example.com", password="123")
        self.assertEqual(response.status_code, 400)

    def test_login_me_refresh_and_logout(self):
        make_user()
        login = self.client.post("/api/v1/auth/login/", {"username": "ana", "password": PASSWORD}, format="json")
        self.assertEqual(login.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")
        self.assertEqual(self.client.get("/api/v1/auth/me/").data["username"], "ana")

        old_refresh = login.cookies[REFRESH].value
        refreshed = self.client.post("/api/v1/auth/refresh/")
        self.assertEqual(refreshed.status_code, 200)
        self.assertNotEqual(refreshed.cookies[REFRESH].value, old_refresh)  # rotação

        # O refresh antigo foi invalidado (blacklist após rotação).
        self.client.cookies[REFRESH] = old_refresh
        self.assertEqual(self.client.post("/api/v1/auth/refresh/").status_code, 401)

        self.client.cookies[REFRESH] = refreshed.cookies[REFRESH].value
        self.assertEqual(self.client.post("/api/v1/auth/logout/").status_code, 204)
        self.assertEqual(self.client.post("/api/v1/auth/refresh/").status_code, 401)

    def test_wrong_password(self):
        make_user()
        response = self.client.post("/api/v1/auth/login/", {"username": "ana", "password": "x"}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertNotIn(REFRESH, response.cookies)

    @override_settings(CORS_ALLOWED_ORIGINS=["http://localhost:3010"])
    def test_refresh_rejects_untrusted_origin(self):
        make_user()
        self.client.post("/api/v1/auth/login/", {"username": "ana", "password": PASSWORD}, format="json")
        response = self.client.post("/api/v1/auth/refresh/", HTTP_ORIGIN="https://evil.example")
        self.assertEqual(response.status_code, 403)
        ok = self.client.post("/api/v1/auth/refresh/", HTTP_ORIGIN="http://localhost:3010")
        self.assertEqual(ok.status_code, 200)

    def test_native_app_flow_uses_body_tokens_without_cookies(self):
        make_user()
        native = {"HTTP_X_CLIENT_PLATFORM": "native"}
        login = self.client.post(
            "/api/v1/auth/login/", {"username": "ana", "password": PASSWORD}, format="json", **native
        )
        self.assertEqual(login.status_code, 200)
        self.assertIn("refresh", login.data)  # vai para o Keychain/Keystore do aparelho
        self.assertNotIn(REFRESH, login.cookies)

        refreshed = self.client.post(
            "/api/v1/auth/refresh/", {"refresh": login.data["refresh"]}, format="json", **native
        )
        self.assertEqual(refreshed.status_code, 200)
        self.assertNotEqual(refreshed.data["refresh"], login.data["refresh"])  # rotação

        reused = self.client.post(
            "/api/v1/auth/refresh/", {"refresh": login.data["refresh"]}, format="json", **native
        )
        self.assertEqual(reused.status_code, 401)  # o refresh antigo foi revogado

        logout = self.client.post(
            "/api/v1/auth/logout/", {"refresh": refreshed.data["refresh"]}, format="json", **native
        )
        self.assertEqual(logout.status_code, 204)
        after = self.client.post(
            "/api/v1/auth/refresh/", {"refresh": refreshed.data["refresh"]}, format="json", **native
        )
        self.assertEqual(after.status_code, 401)

    def test_native_refresh_ignores_cookie(self):
        make_user()
        self.client.post("/api/v1/auth/login/", {"username": "ana", "password": PASSWORD}, format="json")
        response = self.client.post("/api/v1/auth/refresh/", {}, format="json", HTTP_X_CLIENT_PLATFORM="native")
        self.assertEqual(response.status_code, 401)

    def test_refresh_has_its_own_rate_limit(self):
        """Abrir o app várias vezes não pode esgotar o limite do login (e deslogar o usuário)."""
        make_user()
        self.client.post("/api/v1/auth/login/", {"username": "ana", "password": PASSWORD}, format="json")
        for _ in range(15):
            self.assertEqual(self.client.post("/api/v1/auth/refresh/").status_code, 200)
        login = self.client.post("/api/v1/auth/login/", {"username": "ana", "password": PASSWORD}, format="json")
        self.assertEqual(login.status_code, 200)

    def test_protected_endpoint_requires_token(self):
        response = self.client.get("/api/v1/auth/me/")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.data["code"], "not_authenticated")

    def test_delete_account_removes_user_data(self):
        self.login(make_user())
        self.assertEqual(self.client.delete("/api/v1/auth/me/").status_code, 204)
        self.assertFalse(User.objects.exists())
