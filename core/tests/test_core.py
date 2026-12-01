import pytest
from django.urls import reverse


def test_anonymous_get_healthz_returns_ok(client):
    response = client.get(reverse("core:healthz"))
    assert response.status_code == 200
    assert response.content == b"ok"
    assert response["Content-Type"].startswith("text/plain")


@pytest.mark.django_db
def test_anonymous_get_home_redirects_to_login(client):
    response = client.get(reverse("core:home"))
    assert response.status_code == 302
    assert response.url == f"{reverse('accounts:login')}?next={reverse('core:home')}"
