from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from tasks import selectors, services
from tasks.models import Task, TaskHistory
from tasks.tests.factories import make_task, make_user


@pytest.mark.django_db
def test_full_state_machine_and_history_sequence(client, user, other_user):
    today = timezone.localdate()
    # other_user delegates to user
    task = services.create_task(
        other_user,
        {
            "po_ref": "APP-1",
            "task_name": "Approval Flow Task",
            "start_date": today,
            "end_date": today + timedelta(days=5),
            "priority": Task.Priority.NORMAL,
            "assignee_user": user,
            "assignee_name": "",
            "assigner_user": other_user,
            "assigner_name": "",
        },
    )

    # 1. Assignee acknowledges and requests completion
    client.force_login(user)
    r_ack = client.post(
        reverse("tasks:acknowledge", args=[task.pk]),
        {"next": reverse("tasks:assigned_to_me")},
        follow=True,
    )
    assert r_ack.status_code == 200
    assert "Task acknowledged." in r_ack.content.decode()
    task.refresh_from_db()
    assert task.status == Task.Status.IN_PROGRESS
    assert task.acknowledged_at is not None

    r1 = client.post(
        reverse("tasks:request_completion", args=[task.pk]),
        {"note": "First attempt done", "next": reverse("tasks:assigned_to_me")},
        follow=True,
    )
    assert r1.status_code == 200
    assert "Completion request sent." in r1.content.decode()
    task.refresh_from_db()
    assert task.status == Task.Status.AWAITING_REVIEW
    assert task.completion_request == Task.CompletionRequest.AWAITING
    assert task.completion_note == "First attempt done"
    assert task.requested_at is not None

    # 2. Assigner rejects (sends back) with reason
    client.force_login(other_user)
    r2 = client.post(
        reverse("tasks:reject", args=[task.pk]),
        {"reason": "Missing invoice", "next": reverse("tasks:assigned_by_me")},
        follow=True,
    )
    assert r2.status_code == 200
    assert "Task sent back to In Progress." in r2.content.decode()
    task.refresh_from_db()
    assert task.status == Task.Status.IN_PROGRESS
    assert task.completion_request == Task.CompletionRequest.NONE
    assert task.completion_note == ""
    assert task.requested_at is None

    # 3. Assignee requests again
    client.force_login(user)
    r3 = client.post(
        reverse("tasks:request_completion", args=[task.pk]),
        {"note": "Invoice attached"},
    )
    assert r3.status_code == 302

    # 4. Assigner approves
    client.force_login(other_user)
    r4 = client.post(
        reverse("tasks:approve", args=[task.pk]),
        {"next": reverse("tasks:assigned_by_me")},
        follow=True,
    )
    assert r4.status_code == 200
    assert "Task approved and marked completed." in r4.content.decode()
    task.refresh_from_db()
    assert task.status == Task.Status.COMPLETED
    assert task.completed_on == today
    assert task.completion_request == Task.CompletionRequest.NONE
    assert task.completion_note == "Invoice attached"

    # Exact history sequence (ordered chronologically by id)
    rows = list(TaskHistory.objects.filter(task_id=task.pk).order_by("id"))
    assert [r.event for r in rows] == [
        TaskHistory.Event.CREATED,
        TaskHistory.Event.COMPLETION_REQUESTED,
        TaskHistory.Event.REJECTED,
        TaskHistory.Event.COMPLETION_REQUESTED,
        TaskHistory.Event.APPROVED,
        TaskHistory.Event.COMPLETED,
    ]
    assert rows[1].actor == user
    assert rows[1].detail == {"note": "First attempt done"}
    assert rows[2].actor == other_user
    assert rows[2].detail == {"reason": "Missing invoice", "note": "First attempt done"}
    assert rows[3].actor == user
    assert rows[3].detail == {"note": "Invoice attached"}
    assert rows[4].actor == other_user
    assert rows[5].actor == other_user
    assert rows[5].detail == {"via": "approval", "completed_on": today.isoformat()}


@pytest.mark.django_db
def test_role_checks_for_approval_workflow(client, user, other_user):
    third = make_user("third_wf@example.com", "Third User")
    delegated = make_task(other_user, assignee_user=user, assigner_user=other_user)
    self_task = make_task(user, assignee_user=user, assigner_user=user)
    manual_assigner_task = make_task(user, assignee_user=user, assigner_user=None, assigner_name="Boss")

    # Assigner cannot request
    client.force_login(other_user)
    assert client.post(reverse("tasks:request_completion", args=[delegated.pk])).status_code == 403

    # My Work tasks (self or manual assigner) cannot be requested
    client.force_login(user)
    assert client.post(reverse("tasks:request_completion", args=[self_task.pk])).status_code == 403
    assert client.post(reverse("tasks:request_completion", args=[manual_assigner_task.pk])).status_code == 403

    # Third user gets 403 on all three
    client.force_login(third)
    assert client.post(reverse("tasks:request_completion", args=[delegated.pk])).status_code == 403
    assert client.post(reverse("tasks:approve", args=[delegated.pk])).status_code == 403
    assert client.post(reverse("tasks:reject", args=[delegated.pk]), {"reason": "No"}).status_code == 403

    # Assignee cannot approve or reject even when awaiting
    client.force_login(user)
    client.post(reverse("tasks:acknowledge", args=[delegated.pk]))
    client.post(reverse("tasks:request_completion", args=[delegated.pk]))
    assert client.post(reverse("tasks:approve", args=[delegated.pk])).status_code == 403
    assert client.post(reverse("tasks:reject", args=[delegated.pk]), {"reason": "No"}).status_code == 403


@pytest.mark.django_db
def test_state_changed_guards_and_idempotency(client, user, other_user):
    today = timezone.localdate()
    task = make_task(other_user, assignee_user=user, assigner_user=other_user)

    # Acknowledge, then second request -> StateChanged message, only 1 history row
    client.force_login(user)
    client.post(reverse("tasks:acknowledge", args=[task.pk]))
    client.post(reverse("tasks:request_completion", args=[task.pk]), {"note": "Done"})
    r_dup_req = client.post(
        reverse("tasks:request_completion", args=[task.pk]),
        {"note": "Again"},
        follow=True,
    )
    assert "This task was already updated." in r_dup_req.content.decode()
    assert TaskHistory.objects.filter(task_id=task.pk, event=TaskHistory.Event.COMPLETION_REQUESTED).count() == 1

    # Reject, then try to approve -> StateChanged
    client.force_login(other_user)
    client.post(reverse("tasks:reject", args=[task.pk]), {"reason": "Fix typo"})
    r_app_after_rej = client.post(reverse("tasks:approve", args=[task.pk]), follow=True)
    assert "This task was already updated." in r_app_after_rej.content.decode()
    assert TaskHistory.objects.filter(task_id=task.pk, event=TaskHistory.Event.APPROVED).count() == 0

    # Request again, approve twice -> 1 approved row
    client.force_login(user)
    client.post(reverse("tasks:request_completion", args=[task.pk]))
    client.force_login(other_user)
    client.post(reverse("tasks:approve", args=[task.pk]))
    r_dup_app = client.post(reverse("tasks:approve", args=[task.pk]), follow=True)
    assert "This task was already updated." in r_dup_app.content.decode()
    assert TaskHistory.objects.filter(task_id=task.pk, event=TaskHistory.Event.APPROVED).count() == 1

    # Request on completed task -> StateChanged
    completed_task = make_task(
        other_user,
        assignee_user=user,
        assigner_user=other_user,
        status=Task.Status.COMPLETED,
        completed_on=today,
    )
    client.force_login(user)
    r_comp_req = client.post(reverse("tasks:request_completion", args=[completed_task.pk]), follow=True)
    assert "This task was already updated." in r_comp_req.content.decode()


@pytest.mark.django_db
@pytest.mark.parametrize("bad_reason", ["", "   \n\t  ", "x" * 301])
def test_reject_validation_rejects_blank_and_over_300(client, user, other_user, bad_reason):
    task = make_task(
        other_user,
        assignee_user=user,
        assigner_user=other_user,
        status=Task.Status.AWAITING_REVIEW,
        completion_request=Task.CompletionRequest.AWAITING,
        completion_note="Keep me",
        requested_at=timezone.now(),
    )
    client.force_login(other_user)
    resp = client.post(
        reverse("tasks:reject", args=[task.pk]),
        {"reason": bad_reason, "next": reverse("tasks:assigned_by_me")},
        follow=True,
    )
    assert resp.status_code == 200
    task.refresh_from_db()
    assert task.completion_request == Task.CompletionRequest.AWAITING
    assert task.completion_note == "Keep me"
    assert TaskHistory.objects.filter(task_id=task.pk, event=TaskHistory.Event.REJECTED).count() == 0


@pytest.mark.django_db
def test_request_note_over_300_fails(client, user, other_user):
    task = make_task(
        other_user,
        assignee_user=user,
        assigner_user=other_user,
        status=Task.Status.IN_PROGRESS,
        acknowledged_at=timezone.now(),
    )
    client.force_login(user)
    resp = client.post(
        reverse("tasks:request_completion", args=[task.pk]),
        {"note": "n" * 301, "next": reverse("tasks:assigned_to_me")},
        follow=True,
    )
    assert resp.status_code == 200
    assert "300 characters" in resp.content.decode()
    task.refresh_from_db()
    assert task.completion_request == Task.CompletionRequest.NONE


@pytest.mark.django_db
def test_deadline_status_after_approval(client, user, other_user):
    today = timezone.localdate()
    past_task = make_task(
        other_user,
        assignee_user=user,
        assigner_user=other_user,
        start_date=today - timedelta(days=5),
        end_date=today - timedelta(days=1),
        status=Task.Status.AWAITING_REVIEW,
        completion_request=Task.CompletionRequest.AWAITING,
        requested_at=timezone.now(),
    )
    future_task = make_task(
        other_user,
        assignee_user=user,
        assigner_user=other_user,
        start_date=today,
        end_date=today + timedelta(days=5),
        status=Task.Status.AWAITING_REVIEW,
        completion_request=Task.CompletionRequest.AWAITING,
        requested_at=timezone.now(),
    )

    client.force_login(other_user)
    client.post(reverse("tasks:approve", args=[past_task.pk]))
    client.post(reverse("tasks:approve", args=[future_task.pk]))

    assert selectors.dashboard_qs(today=today).get(pk=past_task.pk).deadline_status == "delayed"
    assert selectors.dashboard_qs(today=today).get(pk=future_task.pk).deadline_status == "on_time"


@pytest.mark.django_db
def test_actions_column_ui_and_awaiting_banner_and_filter(client, user, other_user):
    long_note = "A" * 95
    t_wait = make_task(
        other_user,
        task_name="Waiting Task",
        assignee_user=user,
        assigner_user=other_user,
        status=Task.Status.AWAITING_REVIEW,
        completion_request=Task.CompletionRequest.AWAITING,
        completion_note=long_note,
        requested_at=timezone.now(),
    )
    t_plain = make_task(
        other_user,
        task_name="Plain Delegated Task",
        assignee_user=user,
        assigner_user=other_user,
        status=Task.Status.IN_PROGRESS,
        acknowledged_at=timezone.now(),
    )

    # Assignee sees Request Completion for plain, disabled Awaiting approval for awaiting
    client.force_login(user)
    atm_html = client.get(reverse("tasks:assigned_to_me")).content.decode()
    assert "Request Completion" in atm_html
    assert "Awaiting approval" in atm_html
    assert 'id="request-modal"' in atm_html

    # Assigner sees banner, Approve, Reject, truncated note with full title, and ?awaiting=1 filter
    client.force_login(other_user)
    abm_html = client.get(reverse("tasks:assigned_by_me")).content.decode()
    assert "1 completion request awaiting your approval." in abm_html
    assert f'{reverse("tasks:assigned_by_me")}?awaiting=1' in abm_html
    assert ">Approve</button>" in abm_html
    assert ">Reject</button>" in abm_html
    assert f'title="{long_note}"' in abm_html
    assert 'id="reject-modal"' in abm_html

    # ?awaiting=1 shows only awaiting rows and renders hidden awaiting input + chip
    awaiting_resp = client.get(reverse("tasks:assigned_by_me"), {"awaiting": "1"})
    awaiting_html = awaiting_resp.content.decode()
    assert [t.pk for t in awaiting_resp.context["page_obj"]] == [t_wait.pk]
    assert t_plain.task_name not in awaiting_html
    assert "Showing only awaiting requests" in awaiting_html
    assert '<input type="hidden" name="awaiting" value="1">' in awaiting_html


@pytest.mark.django_db
def test_csrf_enforced_on_approval_views(user, other_user):
    task = make_task(other_user, assignee_user=user, assigner_user=other_user)
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(user)
    assert csrf_client.post(reverse("tasks:request_completion", args=[task.pk])).status_code == 403
    csrf_client.force_login(other_user)
    assert csrf_client.post(reverse("tasks:approve", args=[task.pk])).status_code == 403
    assert csrf_client.post(reverse("tasks:reject", args=[task.pk]), {"reason": "x"}).status_code == 403
