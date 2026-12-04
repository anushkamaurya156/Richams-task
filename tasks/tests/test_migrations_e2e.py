from datetime import date, datetime, timedelta
from importlib import import_module
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from tasks import selectors

IST = ZoneInfo("Asia/Kolkata")


@pytest.mark.django_db(transaction=True)
def test_migrations_0002_to_0005_legacy_data_idempotency_and_reverse():
    executor = MigrationExecutor(connection)
    migrate_from = [("tasks", "0002_alter_task_priority")]
    migrate_to = [("tasks", "0005_task_clock_started_at_task_due_at_task_warn_at")]

    executor.migrate(migrate_from)
    old_apps = executor.loader.project_state(migrate_from).apps
    UserModel = old_apps.get_model("accounts", "User")
    TaskModel = old_apps.get_model("tasks", "Task")

    u_assigner = UserModel.objects.create(email="e2e_m1@example.com", full_name="M Assigner", password="x")
    u_assignee = UserModel.objects.create(email="e2e_m2@example.com", full_name="M Assignee", password="x")

    base_day = date(2026, 12, 4)
    created_ref = datetime(2026, 12, 4, 10, 0, 0, tzinfo=IST)

    def _seed(po_ref, **kwargs):
        defaults = {
            "po_ref": po_ref,
            "po_ref_norm": po_ref.lower(),
            "task_name": f"Task {po_ref}",
            "task_name_norm": f"task {po_ref}".lower(),
            "start_date": base_day,
            "end_date": base_day + timedelta(days=3),
            "priority": "normal",
            "status": "pending",
            "completion_request": "none",
            "assignee_user": u_assignee,
            "assigner_user": u_assigner,
            "created_by": u_assigner,
        }
        defaults.update(kwargs)
        obj = TaskModel.objects.create(**defaults)
        TaskModel.objects.filter(pk=obj.pk).update(created_at=created_ref)
        obj.refresh_from_db()
        return obj

    # 1. Open task (future end_date)
    t_open = _seed("L-OPEN", end_date=base_day + timedelta(days=5))
    # 2. Open task with end_date in the past
    t_past = _seed("L-PAST", start_date=base_day - timedelta(days=5), end_date=base_day - timedelta(days=2))
    # 3. Open task with end_date before created_at (zero/negative window)
    t_neg = _seed("L-NEG", start_date=base_day - timedelta(days=4), end_date=base_day - timedelta(days=1))
    # 4. Awaiting-approval task with a note
    t_await = _seed(
        "L-AWAIT",
        completion_request="awaiting",
        completion_note="Please check final report",
        requested_at=created_ref + timedelta(hours=2),
    )
    # 5. Completed task completed on/before end_date (On Time)
    t_done_ontime = _seed(
        "L-DONE-OK",
        end_date=base_day + timedelta(days=2),
        status="completed",
        completed_on=base_day + timedelta(days=2),
    )
    # 6. Completed task completed after end_date (Delayed)
    t_done_late = _seed(
        "L-DONE-LATE",
        end_date=base_day,
        status="completed",
        completed_on=base_day + timedelta(days=1),
    )
    # 7. Task with a followup
    t_followup = _seed("L-FUP", followup="Called vendor at 11am")
    # 8. Task with a manual assignee
    t_manual = _seed("L-MAN", assignee_user=None, assignee_name="External Courier")
    # 9. Self-assigned task
    t_self = _seed("L-SELF", assignee_user=u_assigner, assigner_user=u_assigner)
    # 10. Backdated High-priority completed task (start 26 Nov, end 28 Nov, created 2 Dec, completed 29 Nov)
    t_backdated = _seed(
        "L-BACKDATED",
        start_date=date(2026, 11, 26),
        end_date=date(2026, 11, 28),
        priority="high",
        status="completed",
        completed_on=date(2026, 11, 29),
    )
    TaskModel.objects.filter(pk=t_backdated.pk).update(
        created_at=datetime(2026, 12, 2, 10, 0, 0, tzinfo=IST)
    )

    expected_end_dates = {
        t.pk: t.end_date
        for t in [
            t_open,
            t_past,
            t_neg,
            t_await,
            t_done_ontime,
            t_done_late,
            t_followup,
            t_manual,
            t_self,
            t_backdated,
        ]
    }

    # Migrate 0002 -> 0005
    executor.loader.build_graph()
    executor.migrate(migrate_to)
    new_apps = executor.loader.project_state(migrate_to).apps
    NewTask = new_apps.get_model("tasks", "Task")
    NewTaskAction = new_apps.get_model("tasks", "TaskAction")

    # No open task becomes Pending
    for pk in (t_open.pk, t_past.pk, t_neg.pk, t_followup.pk, t_manual.pk, t_self.pk):
        assert NewTask.objects.get(pk=pk).status == "in_progress"

    # Awaiting task becomes Awaiting Review with completion_requested_at set
    await_row = NewTask.objects.get(pk=t_await.pk)
    assert await_row.status == "awaiting_review"
    assert await_row.completion_requested_at is not None

    # Every task keeps end_date unchanged and has clock_started_at <= warn_at <= due_at
    for task in NewTask.objects.all():
        assert task.end_date == expected_end_dates[task.pk]
        assert task.clock_started_at is not None
        assert task.warn_at is not None
        assert task.due_at is not None
        assert task.clock_started_at <= task.warn_at <= task.due_at

    # Backdated High task has positive Duration (72 hrs, never -72 hrs) and Delayed verdict
    from tasks.deadlines import task_window_label

    backdated_row = NewTask.objects.get(pk=t_backdated.pk)
    assert task_window_label(backdated_row) == "72 hrs"

    # Completed tasks keep their old On Time / Delayed verdict
    probe_now = datetime(2026, 12, 10, 12, 0, 0, tzinfo=IST)
    qs = selectors.dashboard_qs(now=probe_now)
    assert qs.get(pk=t_done_ontime.pk).deadline_status == "on_time"
    assert qs.get(pk=t_done_late.pk).deadline_status == "delayed"
    assert qs.get(pk=t_backdated.pk).deadline_status == "delayed"
    # Overdue open tasks are Delayed (never On Track)
    assert qs.get(pk=t_neg.pk).deadline_status == "delayed"

    # Followup and completion_note became exactly one TaskAction each
    assert NewTaskAction.objects.filter(task_id=t_followup.pk, kind="migrated").count() == 1
    assert NewTaskAction.objects.filter(task_id=t_await.pk, kind="completion_requested").count() == 1

    # Running data steps twice creates no duplicates
    m0003 = import_module("tasks.migrations.0003_taskaction")
    m0004 = import_module("tasks.migrations.0004_remove_task_completed_has_date_and_more")
    m0005 = import_module("tasks.migrations.0005_task_clock_started_at_task_due_at_task_warn_at")
    m0003.backfill_task_actions(new_apps, None)
    m0004.migrate_task_statuses(new_apps, None)
    m0005.backfill_deadline_clock(new_apps, None)

    assert NewTaskAction.objects.filter(task_id=t_followup.pk, kind="migrated").count() == 1
    assert NewTaskAction.objects.filter(task_id=t_await.pk, kind="completion_requested").count() == 1

    # Reverse migration works down to 0002 without errors
    executor.loader.build_graph()
    executor.migrate(migrate_from)
    executor.loader.build_graph()
    executor.migrate(migrate_to)
