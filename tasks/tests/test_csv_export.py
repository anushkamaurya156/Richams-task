import csv
import io

import pytest
from django.urls import reverse
from django.utils import timezone

from tasks import services
from tasks.models import Task
from tasks.tests.factories import make_task, make_user


def _parse_csv(response):
    content = b"".join(response.streaming_content).decode("utf-8-sig")
    return list(csv.reader(io.StringIO(content)))


@pytest.mark.django_db
def test_csv_export_requires_login(client):
    resp = client.get(reverse("tasks:export_csv"))
    assert resp.status_code == 302
    assert reverse("accounts:login") in resp.url


@pytest.mark.django_db
def test_csv_export_exports_all_pages_and_special_characters(client, user, other_user):
    today = timezone.localdate()
    for i in range(30):
        make_task(
            user,
            po_ref=f"PO-{i:03d}",
            task_name=f'Task {i}, "quoted"',
            details=f"Line 1\nLine 2 for {i}",
            followup="Follow-up: café & check",
            assignee_user=user,
            assigner_user=user,
        )

    client.force_login(user)
    resp = client.get(reverse("tasks:export_csv"), {"scope": "dashboard"})
    assert resp.status_code == 200
    assert resp["Content-Type"].startswith("text/csv")
    expected_name = f"richams_tasks_{today.isoformat()}.csv"
    assert f'filename="{expected_name}"' in resp["Content-Disposition"]

    rows = _parse_csv(resp)
    assert rows[0][0] == "PO/Ref"
    assert len(rows) == 31  # 1 header + 30 tasks (exceeds 25-row pagination)
    task_names = {r[1] for r in rows[1:]}
    assert 'Task 0, "quoted"' in task_names
    assert 'Task 29, "quoted"' in task_names
    details_set = {r[5] for r in rows[1:]}
    assert "Line 1\nLine 2 for 0" in details_set
    assert rows[1][16] == "Follow-up: café & check"


@pytest.mark.django_db
def test_csv_export_respects_scope_and_filters_vs_all(client, user, other_user):
    third_user = make_user("user3@example.com", "User Three")
    make_task(
        user,
        po_ref="PO-MY",
        task_name="My Own Task",
        priority=Task.Priority.HIGH,
        assignee_user=user,
        assigner_user=user,
    )
    make_task(
        other_user,
        po_ref="PO-OTHER",
        task_name="Other Users Task",
        priority=Task.Priority.LOW,
        assignee_user=third_user,
        assigner_user=other_user,
    )

    client.force_login(user)

    # my_work scope must exclude other users' tasks
    my_rows = _parse_csv(client.get(reverse("tasks:export_csv"), {"scope": "my_work"}))
    assert [r[0] for r in my_rows[1:]] == ["PO-MY"]

    # Filtered dashboard export
    filtered_rows = _parse_csv(
        client.get(reverse("tasks:export_csv"), {"scope": "dashboard", "priority": "low"})
    )
    assert [r[0] for r in filtered_rows[1:]] == ["PO-OTHER"]

    # all=1 ignores filters in that scope
    all_rows = _parse_csv(
        client.get(reverse("tasks:export_csv"), {"scope": "dashboard", "priority": "low", "all": "1"})
    )
    assert {r[0] for r in all_rows[1:]} == {"PO-MY", "PO-OTHER"}


@pytest.mark.django_db
def test_csv_export_includes_approval_and_rejection_notes(client, user, other_user):
    t_approved = make_task(
        user,
        po_ref="PO-APP",
        task_name="Approved Task",
        assignee_user=other_user,
        assigner_user=user,
    )
    services.acknowledge_task(other_user, t_approved.pk)
    services.request_completion(other_user, t_approved.pk, note="Completed & verified")
    services.approve_completion(user, t_approved.pk)

    t_rejected = make_task(
        user,
        po_ref="PO-REJ",
        task_name="Rejected Task",
        assignee_user=other_user,
        assigner_user=user,
    )
    services.acknowledge_task(other_user, t_rejected.pk)
    services.request_completion(other_user, t_rejected.pk, note="First draft")
    services.reject_completion(user, t_rejected.pk, reason="Needs final sign-off")

    client.force_login(other_user)
    rows = _parse_csv(client.get(reverse("tasks:export_csv"), {"scope": "assigned_to_me"}))
    by_ref = {r[0]: r for r in rows[1:]}

    assert by_ref["PO-APP"][17] == "Completed & verified"
    assert by_ref["PO-APP"][18] == ""
    assert by_ref["PO-REJ"][17] == ""
    assert by_ref["PO-REJ"][18] == "Needs final sign-off"


@pytest.mark.django_db
def test_export_csv_button_appears_on_task_list_pages(client, user):
    client.force_login(user)
    body = client.get(reverse("tasks:dashboard")).content.decode()
    assert "Export CSV" in body
    assert reverse("tasks:export_csv") in body

    filtered_body = client.get(reverse("tasks:dashboard"), {"status": "pending"}).content.decode()
    assert "Export Filtered Tasks" in filtered_body
    assert "Export All Accessible Tasks" in filtered_body


@pytest.mark.django_db
def test_csv_export_neutralizes_formula_prefixes(client, user):
    make_task(
        user,
        po_ref="PO-EQ",
        task_name='=HYPERLINK("http://x","y")',
        details="+1+2",
    )
    make_task(
        user,
        po_ref="PO-MIN",
        task_name="Normal Task",
        details="-cmd|calc",
    )
    make_task(
        user,
        po_ref="PO-AT",
        task_name="Another Normal Task",
        details="@SUM(A1:A2)",
    )

    client.force_login(user)
    rows = _parse_csv(client.get(reverse("tasks:export_csv"), {"scope": "dashboard"}))
    by_ref = {r[0]: r for r in rows[1:]}

    assert by_ref["PO-EQ"][1] == '\'=HYPERLINK("http://x","y")'
    assert by_ref["PO-EQ"][5] == "'+1+2"
    assert by_ref["PO-MIN"][1] == "Normal Task"
    assert by_ref["PO-MIN"][5] == "'-cmd|calc"
    assert by_ref["PO-AT"][1] == "Another Normal Task"
    assert by_ref["PO-AT"][5] == "'@SUM(A1:A2)"
