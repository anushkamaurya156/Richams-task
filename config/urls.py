from django.urls import include, path

urlpatterns = [
    path("accounts/", include("accounts.urls")),
    path("admin-panel/", include("accounts.admin_urls")),
    path("", include("tasks.urls")),
    path("", include("core.urls")),
]
