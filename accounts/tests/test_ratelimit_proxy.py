import pytest
from django.test import override_settings
from django.urls import reverse


def _register_payload():
    return {
        "email": "nobody@example.com",
        "invite_code": "AAAA-BBBB",
        "full_name": "Test User",
        "password1": "StrongPass987!",
        "password2": "StrongPass987!",
    }


@pytest.mark.django_db
@override_settings(RATELIMIT_IP_META_KEY="config.settings.ratelimit_client_ip")
def test_ratelimit_keys_by_rightmost_xff_when_proxy_trusted(client):
    url = reverse("accounts:register")
    payload = _register_payload()

    for _ in range(10):
        resp = client.post(
            url,
            payload,
            REMOTE_ADDR="10.0.0.1",
            HTTP_X_FORWARDED_FOR="1.1.1.1, 203.0.113.10",
        )
        assert resp.status_code == 200

    blocked = client.post(
        url,
        payload,
        REMOTE_ADDR="10.0.0.1",
        HTTP_X_FORWARDED_FOR="1.1.1.1, 203.0.113.10",
    )
    assert blocked.status_code == 403

    # Different proxy-appended (rightmost) IP is rate-limited separately,
    # even with the same spoofed leftmost IP and same proxy REMOTE_ADDR.
    other_client = client.post(
        url,
        payload,
        REMOTE_ADDR="10.0.0.1",
        HTTP_X_FORWARDED_FOR="1.1.1.1, 203.0.113.20",
    )
    assert other_client.status_code == 200


@pytest.mark.django_db
def test_ratelimit_ignores_xff_when_proxy_not_trusted(client):
    url = reverse("accounts:register")
    payload = _register_payload()

    for i in range(10):
        resp = client.post(
            url,
            payload,
            REMOTE_ADDR="10.0.0.1",
            HTTP_X_FORWARDED_FOR=f"203.0.113.{10 + i}",
        )
        assert resp.status_code == 200

    blocked = client.post(
        url,
        payload,
        REMOTE_ADDR="10.0.0.1",
        HTTP_X_FORWARDED_FOR="203.0.113.99",
    )
    assert blocked.status_code == 403
