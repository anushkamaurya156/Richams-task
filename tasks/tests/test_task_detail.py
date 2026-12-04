from datetime import date, timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from tasks import selectors
from tasks.models import Task, TaskHistory
from tasks.tests.factories import make_task, make_user


@pytest.mark.django_db
def test_task_get_absolute_url(user):
    task = make_task(user)
    assert task.get_absolute_url() == reverse("tasks:detail", args=[task.pk])


@pytest.mark.django_db
def test_anonymous_user_redirected_to_login(client, user):
    task = make_task(user)
    resp = client.get(reverse("tasks:detail", args=[task.pk]))
    assert resp.status_code == 302
    assert reverse("accounts:login") in resp.url


@pytest.mark.django_db
def test_any_logged_in_user_can_view_any_task(client, user, other_user):
    task = make_task(user, po_ref="PO-999", task_name="Private Work", details="Secret details")
    client.force_login(other_user)
    resp = client.get(reverse("tasks:detail", args=[task.pk]))
    assert resp.status_code == 200
    body = resp.content.decode()
    assert "PO-999 - Private Work" in body
    assert "Secret details" in body


@pytest.mark.django_db
def test_unknown_task_id_returns_404(client, user):
    client.force_login(user)
    resp = client.get(reverse("tasks:detail", args=[999999]))
    assert resp.status_code == 404


@pytest.mark.django_db
def test_back_link_uses_validated_next_or_dashboard(client, user):
    task = make_task(user)
    client.force_login(user)

    resp_default = client.get(reverse("tasks:detail", args=[task.pk]))
    assert f'href="{reverse("tasks:dashboard")}"' in resp_default.content.decode()

    next_path = f"{reverse('tasks:my_work')}?status=pending"
    resp_next = client.get(reverse("tasks:detail", args=[task.pk]), {"next": next_path})
    assert f'href="{next_path}"' in resp_next.content.decode()

    resp_evil = client.get(reverse("tasks:detail", args=[task.pk]), {"next": "https://evil.example/phish"})
    body_evil = resp_evil.content.decode()
    assert "https://evil.example/phish" not in body_evil
    assert f'href="{reverse("tasks:dashboard")}"' in body_evil


@pytest.mark.django_db
def test_history_is_newest_first_and_limited_to_100(client, user):
    task = make_task(user)
    base_time = timezone.now()
    entries = []
    for i in range(105):
        entry = TaskHistory.objects.create(
            task_id=task.pk,
            task_label=str(task),
            event=TaskHistory.Event.EDITED,
            actor=user,
            detail={"changes": {"PO/Ref": [f"PO-{i}", f"PO-{i + 1}"]}},
        )
        TaskHistory.objects.filter(pk=entry.pk).update(created_at=base_time + timedelta(minutes=i))
        entries.append(entry)

    qs = list(selectors.task_history(task.pk))
    assert len(qs) == 100
    assert qs[0].pk == entries[-1].pk
    assert qs[-1].pk == entries[5].pk

    client.force_login(user)
    resp = client.get(reverse("tasks:detail", args=[task.pk]))
    body = resp.content.decode()
    assert body.index("PO-104 -&gt; PO-105") < body.index("PO-5 -&gt; PO-6")


@pytest.mark.django_db
def test_every_history_event_type_renders_expected_text_and_edit_diffs(client, user, other_user):
    task = make_task(
        user,
        po_ref="PO-10",
        task_name="Build Widget",
        start_date=date(2026, 12, 1),
        end_date=date(2026, 12, 10),
        assignee_user=other_user,
        assigner_user=user,
    )
    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=str(task),
        event=TaskHistory.Event.CREATED,
        actor=user,
        detail={},
    )
    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=str(task),
        event=TaskHistory.Event.EDITED,
        actor=user,
        detail={
            "changes": {
                "PO/Ref": ["PO-10", "PO-11"],
                "Task Name": ["Build Widget", "Build Pro Widget"],
                "Start Date": ["2026-12-01", "2026-12-02"],
                "End Date": ["2026-12-10", "2026-12-15"],
                "Details": ["Old d", "New d"],
                "Assignee": ["User Two", "User One"],
                "Assigned By": ["User One", "Manual Boss"],
                "Priority": ["normal", "high"],
                "Latest Action / Follow-up": ["", "Called vendor"],
            },
            "note": "Completion request cancelled because the assignee changed.",
        },
    )
    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=str(task),
        event=TaskHistory.Event.COMPLETION_REQUESTED,
        actor=other_user,
        detail={"note": "Ready for review"},
    )
    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=str(task),
        event=TaskHistory.Event.REJECTED,
        actor=user,
        detail={"reason": "Missing test report", "note": "Ready for review"},
    )
    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=str(task),
        event=TaskHistory.Event.APPROVED,
        actor=user,
        detail={},
    )
    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=str(task),
        event=TaskHistory.Event.COMPLETED,
        actor=user,
        detail={"via": "approval", "completed_on": "2026-12-05"},
    )

    client.force_login(user)
    resp = client.get(reverse("tasks:detail", args=[task.pk]))
    body = resp.content.decode()

    assert "Task created" in body
    assert "PO/Ref: PO-10 -&gt; PO-11" in body
    assert "Task Name: Build Widget -&gt; Build Pro Widget" in body
    assert "Start Date: 01 Dec 2026 -&gt; 02 Dec 2026" in body
    assert "End Date: 10 Dec 2026 -&gt; 15 Dec 2026" in body
    assert "Details: Old d -&gt; New d" in body
    assert "Assignee: User Two -&gt; User One" in body
    assert "Assigned By: User One -&gt; Manual Boss" in body
    assert "Priority: normal -&gt; high" in body
    assert "Latest Action / Follow-up: (empty) -&gt; Called vendor" in body
    assert "Completion request cancelled because the assignee changed." in body
    assert "Completion requested" in body
    assert "Ready for review" in body
    assert "Completion rejected" in body
    assert "Reason: Missing test report" in body
    assert "Completion approved" in body
    assert "Marked completed on 05 Dec 2026" in body


@pytest.mark.django_db
def test_edit_diff_empty_values_render_empty_placeholder_on_both_sides(client, user):
    task = make_task(user)
    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=str(task),
        event=TaskHistory.Event.EDITED,
        actor=user,
        detail={
            "changes": {
                "Details": ["Old details", ""],
                "Latest Action / Follow-up": ["", "Called client"],
                "End Date": ["2026-12-05", "2026-12-12"],
            }
        },
    )

    client.force_login(user)
    resp = client.get(reverse("tasks:detail", args=[task.pk]))
    body = resp.content.decode()

    assert "Details: Old details -&gt; (empty)" in body
    assert "Latest Action / Follow-up: (empty) -&gt; Called client" in body
    assert "End Date: 05 Dec 2026 -&gt; 12 Dec 2026" in body


@pytest.mark.django_db
def test_removed_actor_shows_unknown_user(client, user):
    temp_actor = make_user("temp@example.com", "Temp Actor")
    task = make_task(user)
    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=str(task),
        event=TaskHistory.Event.CREATED,
        actor=temp_actor,
        detail={},
    )
    temp_actor.delete()

    client.force_login(user)
    resp = client.get(reverse("tasks:detail", args=[task.pk]))
    assert "Unknown user" in resp.content.decode()


@pytest.mark.django_db
def test_xss_payloads_are_html_escaped(client, user, other_user):
    xss = "<script>alert(1)</script>"
    task = make_task(
        user,
        task_name=f"Task {xss}",
        details=f"Details {xss}",
        followup=f"Followup {xss}",
        assignee_user=other_user,
        assigner_user=user,
        status=Task.Status.AWAITING_REVIEW,
        completion_request=Task.CompletionRequest.AWAITING,
        completion_note=f"Note {xss}",
    )
    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=str(task),
        event=TaskHistory.Event.COMPLETION_REQUESTED,
        actor=other_user,
        detail={"note": f"HistNote {xss}"},
    )
    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=str(task),
        event=TaskHistory.Event.REJECTED,
        actor=user,
        detail={"reason": f"Reason {xss}"},
    )

    client.force_login(user)
    resp = client.get(reverse("tasks:detail", args=[task.pk]))
    body = resp.content.decode()

    assert xss not in body
    escaped = "&lt;script&gt;alert(1)&lt;/script&gt;"
    assert f"Task {escaped}" in body
    assert f"Details {escaped}" in body
    assert f"Followup {escaped}" in body
    assert f"Note {escaped}" in body
    assert f"HistNote {escaped}" in body
    assert f"Reason: Reason {escaped}" in body


@pytest.mark.django_db
def test_action_buttons_appear_only_as_allowed_by_actions_for(client, user, other_user):
    third_user = make_user("user3@example.com", "User Three")
    delegated = make_task(
        user,
        assignee_user=other_user,
        assigner_user=user,
        status=Task.Status.IN_PROGRESS,
        acknowledged_at=timezone.now(),
        completion_request=Task.CompletionRequest.NONE,
    )

    # Third party sees no action buttons
    client.force_login(third_user)
    body_third = client.get(reverse("tasks:detail", args=[delegated.pk])).content.decode()
    assert f'action="{reverse("tasks:complete", args=[delegated.pk])}"' not in body_third
    assert f'action="{reverse("tasks:delete", args=[delegated.pk])}"' not in body_third
    assert f'data-action-url="{reverse("tasks:request_completion", args=[delegated.pk])}"' not in body_third
    assert f'action="{reverse("tasks:approve", args=[delegated.pk])}"' not in body_third

    # Assignee sees Request Completion only
    client.force_login(other_user)
    body_assignee = client.get(reverse("tasks:detail", args=[delegated.pk])).content.decode()
    assert f'data-action-url="{reverse("tasks:request_completion", args=[delegated.pk])}"' in body_assignee
    assert f'action="{reverse("tasks:delete", args=[delegated.pk])}"' not in body_assignee
    assert f'action="{reverse("tasks:approve", args=[delegated.pk])}"' not in body_assignee

    # Assigner sees Edit and Delete (and Approve/Reject once awaiting)
    delegated.status = Task.Status.AWAITING_REVIEW
    delegated.completion_request = Task.CompletionRequest.AWAITING
    delegated.save(update_fields=["status", "completion_request"])
    client.force_login(user)
    body_assigner = client.get(reverse("tasks:detail", args=[delegated.pk])).content.decode()
    assert reverse("tasks:edit", args=[delegated.pk]) in body_assigner
    assert f'action="{reverse("tasks:delete", args=[delegated.pk])}"' in body_assigner
    assert f'action="{reverse("tasks:approve", args=[delegated.pk])}"' in body_assigner
    assert f'data-action-url="{reverse("tasks:reject", args=[delegated.pk])}"' in body_assigner
    assert 'id="request-modal"' in body_assigner
    assert 'id="reject-modal"' in body_assigner


@pytest.mark.django_db
def test_table_task_name_links_to_detail_with_next_parameter(client, user):
    task = make_task(user, task_name="Linked Task")
    client.force_login(user)

    resp = client.get(reverse("tasks:dashboard"), {"status": "pending"})
    body = resp.content.decode()
    expected_href = f'{reverse("tasks:detail", args=[task.pk])}?next=/dashboard/%3Fstatus%3Dpending'
    assert expected_href in body

    detail_resp = client.get(reverse("tasks:detail", args=[task.pk]), {"next": "/dashboard/?status=pending"})
    assert 'href="/dashboard/?status=pending"' in detail_resp.content.decode()


@pytest.mark.django_db
def test_detail_view_query_count_constant_with_5_and_50_history_rows(client, user):
    task_5 = make_task(user, task_name="Task 5")
    for _ in range(5):
        TaskHistory.objects.create(
            task_id=task_5.pk,
            task_label=str(task_5),
            event=TaskHistory.Event.EDITED,
            actor=user,
            detail={"changes": {"PO/Ref": ["A", "B"]}},
        )

    task_50 = make_task(user, task_name="Task 50")
    for _ in range(50):
        TaskHistory.objects.create(
            task_id=task_50.pk,
            task_label=str(task_50),
            event=TaskHistory.Event.EDITED,
            actor=user,
            detail={"changes": {"PO/Ref": ["A", "B"]}},
        )

    client.force_login(user)
    # Warm up session/auth before measuring
    client.get(reverse("tasks:detail", args=[task_5.pk]))

    with CaptureQueriesContext(connection) as ctx_5:
        resp_5 = client.get(reverse("tasks:detail", args=[task_5.pk]))
    assert resp_5.status_code == 200

    with CaptureQueriesContext(connection) as ctx_50:
        resp_50 = client.get(reverse("tasks:detail", args=[task_50.pk]))
    assert resp_50.status_code == 200

    assert len(ctx_5) == len(ctx_50)
