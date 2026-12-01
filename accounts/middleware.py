from django.conf import settings
from django.contrib import messages
from django.shortcuts import redirect
from django.urls import reverse


class ForcePasswordChangeMiddleware:
    """Redirect authenticated users with must_change_password=True to password change."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and user.must_change_password:
            password_change_url = reverse("accounts:password_change")
            logout_url = reverse("accounts:logout")
            healthz_url = reverse("core:healthz")
            static_prefix = "/" + str(settings.STATIC_URL).lstrip("/")

            path = request.path
            if (
                path not in (password_change_url, logout_url, healthz_url)
                and not path.startswith(static_prefix)
            ):
                messages.warning(request, "Please set a new password to continue.")
                return redirect("accounts:password_change")

        return self.get_response(request)
