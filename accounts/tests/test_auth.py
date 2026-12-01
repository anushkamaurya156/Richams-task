import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.urls import reverse

User = get_user_model()


@pytest.mark.django_db
def test_create_user_lowercases_and_strips_email():
    user = User.objects.create_user(
        email="  Alice.Smith@Example.COM  ",
        password="strong-password-123",
        full_name="Alice Smith",
    )
    assert user.email == "alice.smith@example.com"
    assert user.is_staff is False
    assert user.is_superuser is False


@pytest.mark.django_db
@pytest.mark.parametrize("bad_email", ["", "   ", None])
def test_create_user_with_no_email_raises_value_error(bad_email):
    with pytest.raises(ValueError):
        User.objects.create_user(
            email=bad_email,
            password="strong-password-123",
            full_name="No Email",
        )


@pytest.mark.django_db
def test_create_superuser_sets_staff_and_superuser():
    admin = User.objects.create_superuser(
        email="Admin@Example.com",
        password="strong-password-123",
        full_name="Admin User",
    )
    assert admin.email == "admin@example.com"
    assert admin.is_staff is True
    assert admin.is_superuser is True


@pytest.mark.django_db
def test_duplicate_email_case_insensitive_fails():
    User.objects.create_user(
        email="user@example.com",
        password="strong-password-123",
        full_name="User One",
    )
    with pytest.raises(IntegrityError):
        User.objects.create_user(
            email="USER@EXAMPLE.COM",
            password="strong-password-123",
            full_name="User Two",
        )


@pytest.mark.django_db
def test_anonymous_get_login_returns_200(client):
    response = client.get(reverse("accounts:login"))
    assert response.status_code == 200


@pytest.mark.django_db
def test_login_with_mixed_case_email_works(client):
    User.objects.create_user(
        email="jane@example.com",
        password="strong-password-123",
        full_name="Jane Doe",
    )
    response = client.post(
        reverse("accounts:login"),
        {"username": "  JaNe@Example.COM ", "password": "strong-password-123"},
    )
    assert response.status_code == 302
    assert response.url == reverse("tasks:dashboard")
    assert "_auth_user_id" in client.session


@pytest.mark.django_db
def test_inactive_user_login_shows_deactivated_message(client):
    User.objects.create_user(
        email="inactive@example.com",
        password="strong-password-123",
        full_name="Inactive User",
        is_active=False,
    )
    response = client.post(
        reverse("accounts:login"),
        {"username": "inactive@example.com", "password": "strong-password-123"},
    )
    assert response.status_code == 200
    assert (
        "This account has been deactivated. Contact the Admin."
        in response.content.decode()
    )


@pytest.mark.django_db
def test_post_logout_logs_out_and_redirects(client):
    user = User.objects.create_user(
        email="bob@example.com",
        password="strong-password-123",
        full_name="Bob User",
    )
    client.force_login(user)
    response = client.post(reverse("accounts:logout"))
    assert response.status_code == 302
    assert response.url == reverse("accounts:login")
    assert "_auth_user_id" not in client.session


@pytest.mark.django_db
def test_get_logout_returns_405(client):
    user = User.objects.create_user(
        email="bob@example.com",
        password="strong-password-123",
        full_name="Bob User",
    )
    client.force_login(user)
    response = client.get(reverse("accounts:logout"))
    assert response.status_code == 405
