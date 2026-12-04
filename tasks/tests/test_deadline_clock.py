from datetime import datetime, time, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.urls import reverse
from django.utils import timezone

from tasks import deadlines, selectors, services
from tasks.models import Task, TaskAction
from tasks.tests.factories import make_task, make_user


@pytest.mark.django_db
@pytest.mark.parametrize(
    "priority,window_hours,warn_hours",
    [
        (Task.Priority.URGENT, 8, 6),
        (Task.Priority.HIGH, 24, 18),
        (Task.Priority.NORMAL, 36, 27),
        (Task.Priority.LOW, 72, 54),
    ],
)
def test_priority_clock_boundaries_db_and_python_match(user, priority, window_hours, warn_hours):
    t0 = datetime(2026, 12, 1, 9, 0, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    task = services.create_task(
        user,
        {
            "po_ref": f"CLK-{priority}",
            "task_name": f"Clock {priority}",
            "start_date": t0.date(),
            "priority": priority,
            "assignee_user": user,
            "assignee_name": "",
            "assigner_user": user,
            "assigner_name": "",
        },
        now=t0,
    )
    assert task.clock_started_at == t0
    assert task.due_at == t0 + timedelta(hours=window_hours)
    assert task.warn_at == t0 + timedelta(hours=warn_hours)
    assert task.end_date == task.due_at.astimezone(deadlines.IST).date()

    probes = [
        (task.warn_at - timedelta(seconds=1), "on_track"),
        (task.warn_at, "near"),
        (task.due_at, "near"),
        (task.due_at + timedelta(seconds=1), "delayed"),
    ]
    for probe_now, expected_status in probes:
        db_row = selectors.dashboard_qs(now=probe_now).get(pk=task.pk)
        py_info = task.deadline_info(now=probe_now)
        assert db_row.deadline_status == expected_status
        assert py_info["status"] == expected_status


@pytest.mark.django_db
def test_clock_stops_at_completion_request_and_review_delay_does_not_penalize(user, other_user):
    t0 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    task = services.create_task(
        user,
        {
            "po_ref": "CLK-STOP",
            "task_name": "Stop Clock Task",
            "start_date": t0.date(),
            "priority": Task.Priority.URGENT,
            "assignee_user": other_user,
            "assignee_name": "",
            "assigner_user": user,
            "assigner_name": "",
        },
        now=t0,
    )
    services.acknowledge_task(other_user, task.pk)

    # Assignee requests completion 2 hours before due_at
    req_time = task.due_at - timedelta(hours=2)
    services.request_completion(other_user, task.pk, note="Ready")
    Task.objects.filter(pk=task.pk).update(completion_requested_at=req_time, requested_at=req_time)
    task.refresh_from_db()

    # Even 10 hours later (well past due_at), status is still on_time
    late_now = task.due_at + timedelta(hours=10)
    assert selectors.dashboard_qs(now=late_now).get(pk=task.pk).deadline_status == "on_time"
    info = task.deadline_info(now=late_now)
    assert info["status"] == "on_time"
    assert "Completed 2h 00m early" == info["countdown"]

    # Assigner approves late -> still on_time because finished_at uses completion_requested_at
    services.approve_completion(user, task.pk)
    task.refresh_from_db()
    assert selectors.dashboard_qs(now=late_now).get(pk=task.pk).deadline_status == "on_time"


@pytest.mark.django_db
def test_priority_change_restarts_clock_and_logs_action(user, other_user):
    t0 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    t1 = t0 + timedelta(hours=5)
    task = services.create_task(
        user,
        {
            "po_ref": "CLK-PRIO",
            "task_name": "Reprioritize Me",
            "start_date": t0.date(),
            "priority": Task.Priority.NORMAL,
            "assignee_user": other_user,
            "assignee_name": "",
            "assigner_user": user,
            "assigner_name": "",
        },
        now=t0,
    )
    services.update_task(
        user,
        task.pk,
        {
            "po_ref": task.po_ref,
            "task_name": task.task_name,
            "start_date": task.start_date,
            "details": "",
            "followup": "",
            "priority": Task.Priority.URGENT,
            "assignee_user": other_user,
            "assignee_name": "",
            "assigner_user": user,
            "assigner_name": "",
        },
        now=t1,
    )
    task.refresh_from_db()
    assert task.clock_started_at == t1
    assert task.due_at == t1 + timedelta(hours=8)
    log = TaskAction.objects.filter(task=task, kind=TaskAction.Kind.PRIORITY_CHANGED).get()
    assert "Priority changed from Normal to Urgent" in log.body


@pytest.mark.django_db
def test_deadline_sorting_and_table_rendering(client, user):
    frozen_now = datetime(2026, 12, 4, 12, 0, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    make_task(
        user,
        po_ref="DL-ONTRACK",
        clock_started_at=frozen_now - timedelta(hours=1),
        due_at=frozen_now + timedelta(hours=71),
        warn_at=frozen_now + timedelta(hours=53),
        priority=Task.Priority.LOW,
        status=Task.Status.IN_PROGRESS,
    )
    make_task(
        user,
        po_ref="DL-NEAR",
        clock_started_at=frozen_now - timedelta(hours=20),
        due_at=frozen_now + timedelta(hours=4),
        warn_at=frozen_now - timedelta(hours=2),
        priority=Task.Priority.HIGH,
        status=Task.Status.IN_PROGRESS,
    )
    make_task(
        user,
        po_ref="DL-DELAYED",
        clock_started_at=frozen_now - timedelta(hours=12),
        due_at=frozen_now - timedelta(hours=4),
        warn_at=frozen_now - timedelta(hours=6),
        priority=Task.Priority.URGENT,
        status=Task.Status.IN_PROGRESS,
    )

    qs = selectors.dashboard_qs(now=frozen_now)
    ordered = list(selectors.apply_sort(qs, "deadline", "asc").values_list("po_ref", flat=True))
    assert ordered == ["DL-DELAYED", "DL-NEAR", "DL-ONTRACK"]

    client.force_login(user)
    with patch("django.utils.timezone.now", return_value=frozen_now):
        html = client.get(reverse("tasks:dashboard")).content.decode()
    assert "Urgent \u00b7 \u2264 8 hrs" in html
    assert "Low \u00b7 &gt; 36 hrs" in html
    assert "72 hrs" in html
    assert "2d 23h" in html


@pytest.mark.django_db
def test_zero_or_negative_window_evaluates_delayed_first(user):
    frozen_now = datetime(2026, 12, 4, 12, 0, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    task = make_task(
        user,
        po_ref="NEG-WIN",
        clock_started_at=frozen_now - timedelta(hours=2),
        due_at=frozen_now - timedelta(hours=5),
        warn_at=frozen_now - timedelta(hours=5),
        status=Task.Status.IN_PROGRESS,
    )
    assert task.warn_at <= task.due_at
    assert selectors.dashboard_qs(now=frozen_now).get(pk=task.pk).deadline_status == "delayed"
    assert task.deadline_info(now=frozen_now)["status"] == "delayed"


@pytest.mark.django_db
def test_non_priority_edit_preserves_deadline_clock(user, other_user):
    t0 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    t1 = t0 + timedelta(hours=4)
    task = services.create_task(
        user,
        {
            "po_ref": "NO-RST",
            "task_name": "Keep Clock",
            "start_date": t0.date(),
            "priority": Task.Priority.HIGH,
            "assignee_user": other_user,
            "assignee_name": "",
            "assigner_user": user,
            "assigner_name": "",
        },
        now=t0,
    )
    orig_started, orig_due, orig_warn = task.clock_started_at, task.due_at, task.warn_at

    services.update_task(
        user,
        task.pk,
        {
            "po_ref": "NO-RST-2",
            "task_name": "Keep Clock Updated",
            "start_date": t0.date(),
            "details": "New details",
            "followup": "",
            "priority": Task.Priority.HIGH,
            "assignee_user": other_user,
            "assignee_name": "",
            "assigner_user": user,
            "assigner_name": "",
        },
        now=t1,
    )
    task.refresh_from_db()
    assert task.clock_started_at == orig_started
    assert task.due_at == orig_due
    assert task.warn_at == orig_warn


@pytest.mark.django_db(transaction=True)
def test_migration_0005_backfills_legacy_end_date_without_flipping_to_delayed():
    executor = MigrationExecutor(connection)
    migrate_from = [("tasks", "0004_remove_task_completed_has_date_and_more")]
    migrate_to = [("tasks", "0005_task_clock_started_at_task_due_at_task_warn_at")]

    executor.migrate(migrate_from)
    old_apps = executor.loader.project_state(migrate_from).apps
    UserModel = old_apps.get_model("accounts", "User")
    TaskModel = old_apps.get_model("tasks", "Task")

    u = UserModel.objects.create(email="pc1@example.com", full_name="PC One", password="x")
    today = timezone.localdate()
    future_end = today + timedelta(days=5)

    t_open = TaskModel.objects.create(
        po_ref="PC-OPEN",
        po_ref_norm="pc-open",
        task_name="Legacy Open",
        task_name_norm="legacy open",
        start_date=today,
        end_date=future_end,
        priority="urgent",
        status="in_progress",
        assignee_user=u,
        assigner_user=u,
        created_by=u,
    )

    executor.loader.build_graph()
    executor.migrate(migrate_to)
    NewTask = executor.loader.project_state(migrate_to).apps.get_model("tasks", "Task")
    migrated = NewTask.objects.get(pk=t_open.pk)

    expected_start = min(
        migrated.created_at,
        datetime.combine(today, time(0, 0, 0), tzinfo=ZoneInfo("Asia/Kolkata")),
    )
    expected_due = datetime.combine(future_end, time(23, 59, 59), tzinfo=ZoneInfo("Asia/Kolkata"))
    assert migrated.end_date == future_end
    assert migrated.clock_started_at == expected_start
    assert migrated.due_at == expected_due
    assert migrated.warn_at is not None

    # Reverse and re-apply cleanly
    executor.loader.build_graph()
    executor.migrate(migrate_from)
    executor.loader.build_graph()
    executor.migrate(migrate_to)


@pytest.mark.django_db
def test_window_label_never_negative_or_zero(user):
    now = datetime(2026, 12, 4, 12, 0, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    neg_task = make_task(
        user,
        po_ref="WIN-NEG",
        priority=Task.Priority.HIGH,
        clock_started_at=now,
        due_at=now - timedelta(hours=72),
        warn_at=now - timedelta(hours=72),
    )
    zero_task = make_task(
        user,
        po_ref="WIN-ZERO",
        priority=Task.Priority.URGENT,
        clock_started_at=now,
        due_at=now,
        warn_at=now,
    )
    assert neg_task.window_label == "24 hrs"
    assert zero_task.window_label == "8 hrs"
