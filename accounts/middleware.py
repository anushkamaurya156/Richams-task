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
            exempt_paths = (
                reverse("accounts:password_change"),
                reverse("accounts:logout"),
                reverse("core:healthz"),
                reverse("core:manifest"),
                reverse("core:service_worker"),
                reverse("core:offline"),
            )
            static_prefix = "/" + str(settings.STATIC_URL).lstrip("/")

            path = request.path
            if path not in exempt_paths and not path.startswith(static_prefix):
                messages.warning(request, "Please set a new password to continue.")
                return redirect("accounts:password_change")

        return self.get_response(request)
