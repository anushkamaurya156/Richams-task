import json

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

User = get_user_model()


class PwaEndpointTests(TestCase):
    """Verify public PWA endpoints, headers, and middleware exemptions."""

    def test_manifest_returns_valid_json_for_anonymous_user(self):
        response = self.client.get(reverse("core:manifest"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/manifest+json")

        data = json.loads(response.content.decode("utf-8"))
        self.assertEqual(data["id"], "/")
        self.assertEqual(data["name"], "Richams Task Manager")
        self.assertEqual(data["short_name"], "Richams Tasks")
        self.assertTrue(data["description"])
        self.assertEqual(data["start_url"], f"{reverse('tasks:dashboard')}?source=pwa")
        self.assertEqual(data["scope"], "/")
        self.assertEqual(data["display"], "standalone")
        self.assertEqual(data["theme_color"], "#0f172a")
        self.assertEqual(data["background_color"], "#f6f8fa")
        self.assertEqual(data["orientation"], "any")
        self.assertEqual(data["categories"], ["productivity"])

        icons = {(icon["sizes"], icon["purpose"]) for icon in data["icons"]}
        self.assertIn(("192x192", "any"), icons)
        self.assertIn(("512x512", "any"), icons)
        self.assertIn(("512x512", "maskable"), icons)

    def test_service_worker_returns_200_with_required_headers(self):
        response = self.client.get(reverse("core:service_worker"))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("application/javascript"))
        self.assertEqual(response["Service-Worker-Allowed"], "/")
        self.assertEqual(response["Cache-Control"], "no-cache")
        body = response.content.decode("utf-8")
        self.assertIn("CACHE_VERSION", body)

    def test_offline_page_returns_200_and_is_standalone(self):
        response = self.client.get(reverse("core:offline"))
        self.assertEqual(response.status_code, 200)
        body = response.content.decode("utf-8")
        self.assertIn("You are offline", body)
        self.assertNotIn("csrfmiddlewaretoken", body)
        self.assertNotIn("Personal Task Zone", body)

    def test_dashboard_still_redirects_anonymous_user_to_login(self):
        response = self.client.get(reverse("tasks:dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response.url)

    def test_force_password_change_user_not_redirected_from_pwa_routes(self):
        user = User.objects.create_user(
            email="pwchange@example.com",
            password="StrongPassword123!",
            full_name="PW Change User",
            must_change_password=True,
        )
        self.client.force_login(user)

        for url_name in ("core:manifest", "core:service_worker", "core:offline"):
            response = self.client.get(reverse(url_name))
            self.assertEqual(response.status_code, 200, f"{url_name} was redirected")

    @override_settings(PWA_CACHE_VERSION="shaabc1234")
    def test_service_worker_uses_deploy_cache_version(self):
        response = self.client.get(reverse("core:service_worker"))
        self.assertEqual(response.status_code, 200)
        body = response.content.decode("utf-8")
        self.assertIn('const CACHE_VERSION = "shaabc1234";', body)
