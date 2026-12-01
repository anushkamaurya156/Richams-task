from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.http import require_GET

PWA_THEME_COLOR = "#0f172a"
PWA_BACKGROUND_COLOR = "#f6f8fa"


def home(request: HttpRequest) -> HttpResponse:
    """Redirect authenticated users to the main task dashboard."""
    return redirect("tasks:dashboard")


@login_not_required
def healthz(request: HttpRequest) -> HttpResponse:
    """Return plain-text health status for platform health checks."""
    return HttpResponse("ok", content_type="text/plain")


@login_not_required
@require_GET
def manifest(request: HttpRequest) -> JsonResponse:
    """Serve the Web App Manifest as application/manifest+json."""
    payload = {
        "id": "/",
        "name": "Richams Task Manager",
        "short_name": "Richams Tasks",
        "description": "Internal company task manager for Richams.",
        "start_url": f"{reverse('tasks:dashboard')}?source=pwa",
        "scope": "/",
        "display": "standalone",
        "theme_color": PWA_THEME_COLOR,
        "background_color": PWA_BACKGROUND_COLOR,
        "orientation": "any",
        "categories": ["productivity"],
        "icons": [
            {
                "src": static("icons/icon-192.png"),
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": static("icons/icon-512.png"),
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any",
            },
            {
                "src": static("icons/icon-512-maskable.png"),
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "maskable",
            },
        ],
    }
    return JsonResponse(payload, content_type="application/manifest+json")


@login_not_required
@require_GET
def service_worker(request: HttpRequest) -> HttpResponse:
    """Serve the root-scoped service worker with no-cache headers."""
    static_prefix = "/" + str(settings.STATIC_URL).lstrip("/")
    precache_urls = [
        reverse("core:offline"),
        static("vendor/bootstrap/bootstrap.min.css"),
        static("css/app.css"),
        static("js/app.js"),
        static("js/pwa.js"),
        static("favicon.svg"),
        static("icons/icon-192.png"),
        static("icons/icon-512.png"),
    ]
    response = render(
        request,
        "pwa/sw.js",
        {
            "cache_version": settings.PWA_CACHE_VERSION,
            "offline_url": reverse("core:offline"),
            "static_prefix": static_prefix,
            "precache_urls": precache_urls,
        },
        content_type="application/javascript",
    )
    response["Service-Worker-Allowed"] = "/"
    response["Cache-Control"] = "no-cache"
    return response


@login_not_required
@require_GET
def offline(request: HttpRequest) -> HttpResponse:
    """Serve the standalone offline fallback page."""
    return render(request, "pwa/offline.html")
