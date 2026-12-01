from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from tasks.models import Task, TaskHistory
from tasks.tests.factories import make_task, make_user


def _edit_payload(task, **overrides):
    data = {
        "po_ref": task.po_ref,
        "task_name": task.task_name,
        "start_date": task.start_date.isoformat(),
        "end_date": task.end_date.isoformat(),
        "details": task.details,
        "followup": task.followup,
        "priority": task.priority,
        "assignee": "self",
        "assigned_by": "self",
    }
    data.update(overrides)
    return data


@pytest.mark.django_db
def test_unauthorized_user_gets_403_on_edit_delete_complete(client, user, other_user):
    task = make_task(user, assignee_user=user, assigner_user=user)
    client.force_login(other_user)

    assert client.get(reverse("tasks:edit", args=[task.pk])).status_code == 403
    assert client.post(reverse("tasks:edit", args=[task.pk]), _edit_payload(task)).status_code == 403
    assert client.post(reverse("tasks:delete", args=[task.pk])).status_code == 403
    assert client.post(reverse("tasks:complete", args=[task.pk])).status_code == 403


@pytest.mark.django_db
def test_csrf_enforced_on_post_actions(user):
    task = make_task(user, assignee_user=user, assigner_user=user)
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(user)

    assert csrf_client.post(reverse("tasks:edit", args=[task.pk]), _edit_payload(task)).status_code == 403
    assert csrf_client.post(reverse("tasks:delete", args=[task.pk])).status_code == 403
    assert csrf_client.post(reverse("tasks:complete", args=[task.pk])).status_code == 403


@pytest.mark.django_db
def test_edit_updates_fields_writes_history_diff_and_updates_norm(client, user):
    today = timezone.localdate()
    task = make_task(
        user,
        po_ref="PO-OLD",
        task_name="Old Name",
        start_date=today,
        end_date=today + timedelta(days=5),
        details="Old details",
        followup="Old followup",
        priority=Task.Priority.NORMAL,
    )
    client.force_login(user)
    next_url = reverse("tasks:my_work")
    resp = client.post(
        reverse("tasks:edit", args=[task.pk]),
        _edit_payload(
            task,
            po_ref="PO-NEW",
            task_name="  New Name  ",
            priority=Task.Priority.HIGH,
            next=next_url,
        ),
    )
    assert resp.status_code == 302
    assert resp.url == next_url

    task.refresh_from_db()
    assert task.po_ref == "PO-NEW"
    assert task.task_name == "New Name"
    assert task.task_name_norm == "new name"
    assert task.priority == Task.Priority.HIGH

    hist = TaskHistory.objects.filter(task_id=task.pk, event=TaskHistory.Event.EDITED).get()
    assert hist.detail["changes"]["PO/Ref"] == ["PO-OLD", "PO-NEW"]
    assert hist.detail["changes"]["Task Name"] == ["Old Name", "New Name"]
    assert hist.detail["changes"]["Priority"] == ["normal", "high"]


@pytest.mark.django_db
def test_edit_unchanged_writes_no_history(client, user):
    task = make_task(user, po_ref="PO-SAME", task_name="Same Task")
    client.force_login(user)
    resp = client.post(reverse("tasks:edit", args=[task.pk]), _edit_payload(task), follow=True)
    assert resp.status_code == 200
    assert "No changes to save." in resp.content.decode()
    assert TaskHistory.objects.filter(task_id=task.pk, event=TaskHistory.Event.EDITED).count() == 0


@pytest.mark.django_db
def test_edit_overdue_task_allowed_without_changing_end_date_but_rejects_moving_end_to_past(client, user):
    today = timezone.localdate()
    task = make_task(
        user,
        start_date=today - timedelta(days=10),
        end_date=today - timedelta(days=2),
    )
    client.force_login(user)

    # Unchanged past end_date is allowed
    ok_resp = client.post(
        reverse("tasks:edit", args=[task.pk]),
        _edit_payload(task, details="Updated overdue details"),
    )
    assert ok_resp.status_code == 302
    task.refresh_from_db()
    assert task.details == "Updated overdue details"

    # Moving end_date to another past date is rejected
    bad_resp = client.post(
        reverse("tasks:edit", args=[task.pk]),
        _edit_payload(task, end_date=(today - timedelta(days=1)).isoformat()),
    )
    assert bad_resp.status_code == 200
    assert "End date must be today or later." in bad_resp.content.decode()


@pytest.mark.django_db
def test_edit_enforces_d1_and_no_duplicate_warning(client, user, other_user):
    make_task(user, task_name="Shared Task Name")
    task = make_task(user, task_name="Editable Task", assignee_user=user, assigner_user=user)
    client.force_login(user)

    # D1 violated: neither is self
    d1_resp = client.post(
        reverse("tasks:edit", args=[task.pk]),
        _edit_payload(task, assignee=f"user:{other_user.pk}", assigned_by="manual:Boss"),
    )
    assert d1_resp.status_code == 200
    assert "At least one of Assignee or Assigned By must be you." in d1_resp.content.decode()

    # Duplicate name on edit triggers NO duplicate warning
    dup_resp = client.post(
        reverse("tasks:edit", args=[task.pk]),
        _edit_payload(task, task_name="shared task name"),
    )
    assert dup_resp.status_code == 302
    task.refresh_from_db()
    assert task.task_name == "shared task name"


@pytest.mark.django_db
def test_edit_extending_end_date_of_late_completed_task_turns_on_time(client, user):
    from tasks import selectors

    today = timezone.localdate()
    task = make_task(
        user,
        start_date=today - timedelta(days=10),
        end_date=today - timedelta(days=5),
        status=Task.Status.COMPLETED,
        completed_on=today - timedelta(days=1),
    )
    assert selectors.dashboard_qs(today=today).get(pk=task.pk).deadline_status == "delayed"

    client.force_login(user)
    resp = client.post(
        reverse("tasks:edit", args=[task.pk]),
        _edit_payload(task, end_date=today.isoformat()),
    )
    assert resp.status_code == 302
    assert selectors.dashboard_qs(today=today).get(pk=task.pk).deadline_status == "on_time"


@pytest.mark.django_db
def test_edit_changing_assignee_cancels_awaiting_request(client, user, other_user):
    third = make_user("third@example.com", "Third User")
    task = make_task(
        user,
        assignee_user=other_user,
        assigner_user=user,
        status=Task.Status.PENDING,
        completion_request=Task.CompletionRequest.AWAITING,
        completion_note="Done!",
        requested_at=timezone.now(),
    )
    client.force_login(user)
    resp = client.post(
        reverse("tasks:edit", args=[task.pk]),
        _edit_payload(task, assignee=f"user:{third.pk}", assigned_by="self"),
    )
    assert resp.status_code == 302
    task.refresh_from_db()
    assert task.assignee_user == third
    assert task.completion_request == Task.CompletionRequest.NONE
    assert task.completion_note == ""
    assert task.requested_at is None

    hist = TaskHistory.objects.filter(task_id=task.pk, event=TaskHistory.Event.EDITED).get()
    assert "Completion request cancelled because the assignee changed" in hist.detail.get("note", "")


@pytest.mark.django_db
def test_edit_unchanged_inactive_assignee_accepted_but_new_inactive_rejected(client, user):
    inactive = make_user("inact@example.com", "Inactive Person")
    inactive.is_active = False
    inactive.save(update_fields=["is_active"])

    other_inactive = make_user("inact2@example.com", "Other Inactive")
    other_inactive.is_active = False
    other_inactive.save(update_fields=["is_active"])

    task = make_task(user, assignee_user=inactive, assigner_user=user)
    client.force_login(user)

    # Unchanged inactive assignee is accepted
    ok_resp = client.post(
        reverse("tasks:edit", args=[task.pk]),
        _edit_payload(task, details="Still assigned to inactive", assignee=f"user:{inactive.pk}", assigned_by="self"),
    )
    assert ok_resp.status_code == 302

    # Newly selecting an inactive user is rejected
    bad_resp = client.post(
        reverse("tasks:edit", args=[task.pk]),
        _edit_payload(task, assignee=f"user:{other_inactive.pk}", assigned_by="self"),
    )
    assert bad_resp.status_code == 200
    assert "Selected user is not active or does not exist." in bad_resp.content.decode()


@pytest.mark.django_db
def test_edit_changing_assigner_removes_management_rights(client, user, other_user):
    third = make_user("mgr3@example.com", "Manager Three")
    task = make_task(user, assignee_user=other_user, assigner_user=user)
    client.force_login(user)

    resp = client.post(
        reverse("tasks:edit", args=[task.pk]),
        _edit_payload(task, assignee="self", assigned_by=f"user:{third.pk}"),
    )
    assert resp.status_code == 302
    # Wait: if assignee became self and assigner became third, user is no longer manager!
    assert client.get(reverse("tasks:edit", args=[task.pk])).status_code == 403


@pytest.mark.django_db
def test_delete_preserves_history_and_second_delete_gives_404(client, user):
    task = make_task(user, po_ref="DEL-1", task_name="To Delete")
    TaskHistory.objects.create(
        task_id=task.pk,
        task_label="DEL-1 - To Delete",
        event=TaskHistory.Event.CREATED,
        actor=user,
        detail={},
    )
    client.force_login(user)
    del_url = reverse("tasks:delete", args=[task.pk])

    resp = client.post(del_url, {"next": reverse("tasks:my_work")})
    assert resp.status_code == 302
    assert resp.url == reverse("tasks:my_work")
    assert not Task.objects.filter(pk=task.pk).exists()

    assert TaskHistory.objects.filter(task_id=task.pk, event=TaskHistory.Event.CREATED).exists()
    deleted_hist = TaskHistory.objects.filter(task_id=task.pk, event=TaskHistory.Event.DELETED).get()
    assert deleted_hist.detail["po_ref"] == "DEL-1"

    assert client.post(del_url).status_code == 404


@pytest.mark.django_db
def test_complete_allowed_in_my_work_and_manual_assignee_and_idempotent_state_changed(client, user, other_user):
    today = timezone.localdate()
    t_mw = make_task(user, po_ref="CMP-1", assignee_user=user, assigner_user=user)
    t_man = make_task(user, po_ref="CMP-2", assignee_user=None, assignee_name="Ext", assigner_user=user)
    t_atm = make_task(other_user, po_ref="CMP-3", assignee_user=user, assigner_user=other_user)
    t_abm_reg = make_task(user, po_ref="CMP-4", assignee_user=other_user, assigner_user=user)

    client.force_login(user)

    # Allowed for My Work
    r1 = client.post(reverse("tasks:complete", args=[t_mw.pk]), {"next": reverse("tasks:my_work")})
    assert r1.status_code == 302
    assert r1.url == reverse("tasks:my_work")
    t_mw.refresh_from_db()
    assert t_mw.status == Task.Status.COMPLETED
    assert t_mw.completed_on == today
    hist = TaskHistory.objects.filter(task_id=t_mw.pk, event=TaskHistory.Event.COMPLETED).get()
    assert hist.detail == {"via": "direct", "completed_on": today.isoformat()}

    # Second POST gives StateChanged message and no extra history row
    r2 = client.post(reverse("tasks:complete", args=[t_mw.pk]), {"next": reverse("tasks:my_work")}, follow=True)
    assert r2.status_code == 200
    assert "This task was already updated." in r2.content.decode()
    assert TaskHistory.objects.filter(task_id=t_mw.pk, event=TaskHistory.Event.COMPLETED).count() == 1

    # Allowed for manual assignee
    r_man = client.post(reverse("tasks:complete", args=[t_man.pk]))
    assert r_man.status_code == 302
    t_man.refresh_from_db()
    assert t_man.status == Task.Status.COMPLETED

    # 403 for Assigned to Me and Assigned by Me (registered assignee)
    assert client.post(reverse("tasks:complete", args=[t_atm.pk])).status_code == 403
    assert client.post(reverse("tasks:complete", args=[t_abm_reg.pk])).status_code == 403


@pytest.mark.django_db
def test_next_redirect_ignores_external_urls(client, user):
    task = make_task(user, assignee_user=user, assigner_user=user)
    client.force_login(user)
    resp = client.post(
        reverse("tasks:complete", args=[task.pk]),
        {"next": "https://evil.example.com/phish"},
    )
    assert resp.status_code == 302
    assert resp.url == reverse("tasks:dashboard")
