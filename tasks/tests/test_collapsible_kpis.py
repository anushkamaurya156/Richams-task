import pytest
from django.urls import reverse


@pytest.mark.django_db
def test_dashboard_kpi_section_has_collapsible_markup_and_script(client, user):
    client.force_login(user)
    resp = client.get(reverse("tasks:dashboard"))
    assert resp.status_code == 200
    body = resp.content.decode()

    assert "data-collapsible" in body
    assert f'data-collapsible-key="kpis:{user.pk}"' in body
    assert 'data-collapsible-toggle' in body
    assert 'aria-expanded="true"' in body
    assert 'aria-controls="kpi-panel"' in body
    assert 'id="kpi-panel"' in body
    assert "data-collapsible-panel" in body
    assert "/static/js/collapsible.js" in body


@pytest.mark.django_db
def test_htmx_filter_swap_preserves_collapsible_kpi_attributes(client, user):
    client.force_login(user)
    resp = client.get(
        reverse("tasks:dashboard"),
        {"status": "pending"},
        HTTP_HX_REQUEST="true",
    )
    assert resp.status_code == 200
    body = resp.content.decode()

    assert f'data-collapsible-key="kpis:{user.pk}"' in body
    assert 'aria-expanded="true"' in body
    assert 'aria-controls="kpi-panel"' in body
    assert 'id="kpi-panel"' in body
