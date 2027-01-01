"""Tests for PUBLIC_REGISTRATION_ENABLED toggle on web and API endpoints."""
from django.test import Client, SimpleTestCase, override_settings


class PublicRegistrationToggleTests(SimpleTestCase):
    def setUp(self):
        self.client = Client(HTTP_HOST="127.0.0.1")

    @override_settings(PUBLIC_REGISTRATION_ENABLED=True)
    def test_registration_enabled_shows_form_and_link(self):
        login_resp = self.client.get("/login/")
        self.assertEqual(login_resp.status_code, 200)
        self.assertContains(login_resp, "Create your SaaS workspace")

        reg_resp = self.client.get("/register/")
        self.assertEqual(reg_resp.status_code, 200)
        self.assertContains(reg_resp, "Create Company Workspace")

    @override_settings(PUBLIC_REGISTRATION_ENABLED=False)
    def test_registration_disabled_hides_link_and_blocks_web_and_api(self):
        login_resp = self.client.get("/login/")
        self.assertEqual(login_resp.status_code, 200)
        self.assertNotContains(login_resp, "Create your SaaS workspace")

        reg_get = self.client.get("/register/")
        self.assertEqual(reg_get.status_code, 200)
        self.assertContains(reg_get, "Registration disabled")
        self.assertNotContains(reg_get, "Create Company Workspace")

        reg_post = self.client.post(
            "/register/",
            {
                "full_name": "Blocked User",
                "email": "blocked@example.com",
                "password": "StrongPassword@1",
                "password_confirm": "StrongPassword@1",
                "company_name": "Blocked Co",
            },
        )
        self.assertEqual(reg_post.status_code, 403)
        self.assertContains(reg_post, "disabled", status_code=403)

        api_post = self.client.post(
            "/api/v1/auth/register/",
            data={
                "full_name": "Blocked API",
                "email": "blocked-api@example.com",
                "password": "StrongPassword@1",
                "company_name": "Blocked API Co",
            },
            content_type="application/json",
        )
        self.assertEqual(api_post.status_code, 403)
        self.assertIn("disabled", api_post.json().get("detail", "").lower())
