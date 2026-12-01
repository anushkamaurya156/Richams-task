import pytest
from axes.utils import reset as axes_reset
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import reverse

User = get_user_model()


@pytest.fixture(autouse=True)
def _clear_cache_and_axes(db):
    """Clear cache and reset axes lockouts before each test."""
    cache.clear()
    axes_reset()


@pytest.fixture
def user(db):
    return User.objects.create_user(
        email="user1@example.com",
        password="StrongPassword123!",
        full_name="User One",
    )


@pytest.fixture
def other_user(db):
    return User.objects.create_user(
        email="user2@example.com",
        password="StrongPassword123!",
        full_name="User Two",
    )


@pytest.fixture
def staff_user(db):
    return User.objects.create_user(
        email="admin@example.com",
        password="StrongPassword123!",
        full_name="Admin User",
        is_staff=True,
    )


@pytest.fixture
def login_client(client):
    """Return a helper that logs a test client in via force_login or POST."""

    def _login(user_obj, password=None):
        if password is not None:
            return client.post(
                reverse("accounts:login"),
                {"username": user_obj.email, "password": password},
            )
        client.force_login(user_obj)
        return client

    return _login
