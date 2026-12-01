import pytest
from django.urls import reverse

from tasks.tests.factories import make_task, make_user


@pytest.mark.django_db
class TestLookups:
    def test_anonymous_redirected_to_login(self, client):
        for name in ("tasks:lookup_po_ref", "tasks:lookup_task_name"):
            resp = client.get(reverse(name))
            assert resp.status_code == 302
            assert reverse("accounts:login") in resp.url

    def test_post_returns_405(self, client, user):
        client.force_login(user)
        for name in ("tasks:lookup_po_ref", "tasks:lookup_task_name"):
            resp = client.post(reverse(name))
            assert resp.status_code == 405

    def test_case_insensitive_uniqueness_latest_10_newest_first_and_q_filter(
        self, client, user
    ):
        make_task(user, po_ref="po-alpha", task_name="Alpha Task")
        make_task(user, po_ref="PO-ALPHA", task_name="alpha task")
        for i in range(1, 12):
            make_task(user, po_ref=f"PO-{i:02d}", task_name=f"Task {i:02d}")

        client.force_login(user)
        resp = client.get(reverse("tasks:lookup_po_ref"))
        assert resp.status_code == 200
        results = [item["value"] for item in resp.json()["results"]]
        assert len(results) == 10
        assert results[0] == "PO-11"
        assert results[-1] == "PO-02"
        assert "PO-ALPHA" not in results

        resp_q = client.get(reverse("tasks:lookup_po_ref"), {"q": "alpha"})
        assert resp_q.status_code == 200
        assert resp_q.json()["results"] == [{"value": "PO-ALPHA", "text": "PO-ALPHA"}]

        resp_task_q = client.get(reverse("tasks:lookup_task_name"), {"q": "alpha"})
        assert resp_task_q.status_code == 200
        assert resp_task_q.json()["results"] == [
            {"value": "alpha task", "text": "alpha task"}
        ]
