from django.urls import path

from accounts import views

app_name = "adminpanel"

urlpatterns = [
    path("", views.admin_index, name="index"),
    path("emails/", views.admin_emails, name="emails"),
    path("emails/add/", views.admin_email_add, name="email_add"),
    path(
        "emails/<int:pk>/regenerate/",
        views.admin_email_regenerate,
        name="email_regenerate",
    ),
    path(
        "emails/<int:pk>/delete/",
        views.admin_email_delete,
        name="email_delete",
    ),
    path("users/", views.admin_users, name="users"),
    path(
        "users/<int:pk>/toggle-active/",
        views.admin_user_toggle_active,
        name="user_toggle_active",
    ),
    path(
        "users/<int:pk>/reset-password/",
        views.admin_user_reset_password,
        name="user_reset_password",
    ),
]
