from pathlib import Path

import pytest
from django.conf import settings
from django.urls import reverse

from tasks import services
from tasks.tests.factories import make_task


@pytest.mark.django_db
def test_sticky_navbar_and_reusable_confirm_modal_present(client, user):
    client.force_login(user)
    resp = client.get(reverse("tasks:dashboard"))
    assert resp.status_code == 200
    body = resp.content.decode()
    assert "sticky-top" in body
    assert 'id="app-confirm-modal"' in body
    assert 'id="reset-filters-btn"' in body


def test_no_native_window_confirm_or_alert_in_js():
    js_dir = Path(settings.BASE_DIR) / "static" / "js"
    for path in js_dir.glob("*.js"):
        text = path.read_text(encoding="utf-8")
        assert "window.confirm(" not in text, f"Found window.confirm in {path.name}"
        assert "window.alert(" not in text, f"Found window.alert in {path.name}"


@pytest.mark.django_db
def test_assigned_to_me_shows_completed_badge_and_completion_note(client, user, other_user):
    task = make_task(
        user,
        po_ref="PO-COMP-1",
        task_name="Delegated Completed",
        assignee_user=other_user,
        assigner_user=user,
    )
    services.acknowledge_task(other_user, task.pk)
    services.request_completion(other_user, task.pk, note="Finished all deliverables and verified.")
    services.approve_completion(user, task.pk)

    client.force_login(other_user)
    body = client.get(reverse("tasks:assigned_to_me")).content.decode()
    assert "Completed" in body
    assert "Finished all deliverables and verified." in body


@pytest.mark.django_db
def test_assigned_to_me_and_detail_show_rejected_badge_and_reason(client, user, other_user):
    task = make_task(
        user,
        po_ref="PO-REJ-1",
        task_name="Delegated Rejected",
        assignee_user=other_user,
        assigner_user=user,
    )
    services.acknowledge_task(other_user, task.pk)
    services.request_completion(other_user, task.pk, note="Initial attempt")
    services.reject_completion(user, task.pk, reason="Missing signed QA checklist")

    client.force_login(other_user)
    atm_body = client.get(reverse("tasks:assigned_to_me")).content.decode()
    assert "Rejected" in atm_body
    assert "Missing signed QA checklist" in atm_body
    assert "Request Completion" in atm_body

    detail_body = client.get(reverse("tasks:detail", args=[task.pk])).content.decode()
    assert "Rejected" in detail_body
    assert "Missing signed QA checklist" in detail_body


@pytest.mark.django_db
def test_long_notes_use_expandable_disclosure_in_assigned_to_me(client, user, other_user):
    long_reason = "R" * 95
    task = make_task(
        user,
        po_ref="PO-LONG-1",
        task_name="Long Note Task",
        assignee_user=other_user,
        assigner_user=user,
    )
    services.acknowledge_task(other_user, task.pk)
    services.request_completion(other_user, task.pk, note="Done")
    services.reject_completion(user, task.pk, reason=long_reason)

    client.force_login(other_user)
    body = client.get(reverse("tasks:assigned_to_me")).content.decode()
    assert 'class="note-disclosure' in body
    assert long_reason in body


@pytest.mark.django_db
def test_rerequested_task_clears_rejected_indicator_and_shows_new_note(client, user, other_user):
    task = make_task(
        user,
        po_ref="PO-RE-1",
        task_name="Resubmitted Task",
        assignee_user=other_user,
        assigner_user=user,
    )
    services.acknowledge_task(other_user, task.pk)
    services.request_completion(other_user, task.pk, note="Attempt 1")
    services.reject_completion(user, task.pk, reason="Fix typo")
    services.request_completion(other_user, task.pk, note="Attempt 2 fixed")

    client.force_login(other_user)
    body = client.get(reverse("tasks:assigned_to_me")).content.decode()
    assert "Awaiting Review" in body
    assert "Attempt 2 fixed" in body
    assert "Fix typo" not in body
