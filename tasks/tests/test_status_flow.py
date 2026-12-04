from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.urls import reverse
from django.utils import timezone

from tasks import permissions, services
from tasks.models import Task, TaskAction
from tasks.tests.factories import make_task, make_user


@pytest.mark.django_db
def test_acknowledge_flow_idempotency_and_permissions(client, user, other_user):
    outsider = make_user("out_b@example.com", "Outsider B")
    today = timezone.localdate()
    task = services.create_task(
        user,
        {
            "po_ref": "ACK-1",
            "task_name": "Delegated Ack Task",
            "start_date": today,
            "end_date": today + timedelta(days=2),
            "priority": Task.Priority.NORMAL,
            "assignee_user": other_user,
            "assignee_name": "",
            "assigner_user": user,
            "assigner_name": "",
        },
    )
    assert task.status == Task.Status.PENDING
    assert task.acknowledged_at is None
    assert permissions.can_acknowledge(other_user, task) is True
    assert permissions.can_acknowledge(user, task) is False
    assert permissions.can_request_completion(other_user, task) is False

    # Assigner and outsider cannot acknowledge
    with pytest.raises(PermissionDenied):
        services.acknowledge_task(user, task.pk)
    with pytest.raises(PermissionDenied):
        services.acknowledge_task(outsider, task.pk)

    # Assignee cannot request completion before acknowledging
    with pytest.raises(ValidationError):
        services.request_completion(other_user, task.pk, note="Early")

    # Assignee acknowledges
    acked = services.acknowledge_task(other_user, task.pk)
    assert acked.status == Task.Status.IN_PROGRESS
    assert acked.acknowledged_at is not None
    ack_logs = TaskAction.objects.filter(task=task, kind=TaskAction.Kind.ACKNOWLEDGED)
    assert ack_logs.count() == 1
    assert ack_logs.first().body == "Task acknowledged"

    # Idempotent double-click -> StateChanged, no duplicate log, timestamp preserved
    first_ack_at = acked.acknowledged_at
    with pytest.raises(services.StateChanged):
        services.acknowledge_task(other_user, task.pk)
    task.refresh_from_db()
    assert task.acknowledged_at == first_ack_at
    assert TaskAction.objects.filter(task=task, kind=TaskAction.Kind.ACKNOWLEDGED).count() == 1

    # Now Request Completion is allowed -> Awaiting Review
    assert permissions.can_request_completion(other_user, task) is True
    services.request_completion(other_user, task.pk, note="All checks passed")
    task.refresh_from_db()
    assert task.status == Task.Status.AWAITING_REVIEW
    assert task.completion_requested_at is not None
    req_log = TaskAction.objects.filter(task=task, kind=TaskAction.Kind.COMPLETION_REQUESTED).get()
    assert req_log.body == "Please check the task: All checks passed"


@pytest.mark.django_db
def test_self_assigned_task_auto_acknowledged_and_reassignment_resets_to_pending(user, other_user):
    today = timezone.localdate()
    self_task = services.create_task(
        user,
        {
            "po_ref": "SELF-ACK-1",
            "task_name": "Self Work",
            "start_date": today,
            "end_date": today + timedelta(days=2),
            "priority": Task.Priority.NORMAL,
            "assignee_user": user,
            "assignee_name": "",
            "assigner_user": user,
            "assigner_name": "",
        },
    )
    assert self_task.status == Task.Status.IN_PROGRESS
    assert self_task.acknowledged_at is not None
    assert permissions.can_acknowledge(user, self_task) is False

    # Reassigning to other_user returns it to Pending and logs REASSIGNED
    services.update_task(
        user,
        self_task.pk,
        {
            "po_ref": self_task.po_ref,
            "task_name": self_task.task_name,
            "start_date": self_task.start_date,
            "end_date": self_task.end_date,
            "details": "",
            "followup": "",
            "priority": self_task.priority,
            "assignee_user": other_user,
            "assignee_name": "",
            "assigner_user": user,
            "assigner_name": "",
        },
    )
    self_task.refresh_from_db()
    assert self_task.status == Task.Status.PENDING
    assert self_task.acknowledged_at is None
    assert TaskAction.objects.filter(task=self_task, kind=TaskAction.Kind.REASSIGNED).count() == 1


@pytest.mark.django_db
def test_manual_assignee_auto_acknowledged_on_create_and_reassignment(user, other_user):
    today = timezone.localdate()
    manual_task = services.create_task(
        user,
        {
            "po_ref": "MAN-1",
            "task_name": "External Vendor Task",
            "start_date": today,
            "priority": Task.Priority.NORMAL,
            "assignee_user": None,
            "assignee_name": "External Vendor",
            "assigner_user": user,
            "assigner_name": "",
        },
    )
    assert manual_task.status == Task.Status.IN_PROGRESS
    assert manual_task.acknowledged_at is not None
    ack = TaskAction.objects.filter(task=manual_task, kind=TaskAction.Kind.ACKNOWLEDGED).get()
    assert ack.body == "Task acknowledged (assignee is not an app user)"
    assert permissions.can_complete_directly(user, manual_task) is True

    # Assigner can complete it directly
    services.complete_task_directly(user, manual_task.pk)
    manual_task.refresh_from_db()
    assert manual_task.status == Task.Status.COMPLETED

    # Reassigning a delegated Pending task to a manual assignee auto-acknowledges it
    delegated = services.create_task(
        user,
        {
            "po_ref": "MAN-2",
            "task_name": "Reassign to Manual",
            "start_date": today,
            "priority": Task.Priority.NORMAL,
            "assignee_user": other_user,
            "assignee_name": "",
            "assigner_user": user,
            "assigner_name": "",
        },
    )
    assert delegated.status == Task.Status.PENDING
    services.update_task(
        user,
        delegated.pk,
        {
            "po_ref": delegated.po_ref,
            "task_name": delegated.task_name,
            "start_date": delegated.start_date,
            "details": "",
            "followup": "",
            "priority": delegated.priority,
            "assignee_user": None,
            "assignee_name": "New External",
            "assigner_user": user,
            "assigner_name": "",
        },
    )
    delegated.refresh_from_db()
    assert delegated.status == Task.Status.IN_PROGRESS
    assert delegated.acknowledged_at is not None
    assert TaskAction.objects.filter(
        task=delegated,
        kind=TaskAction.Kind.ACKNOWLEDGED,
        body="Task acknowledged (assignee is not an app user)",
    ).exists()


@pytest.mark.django_db
def test_awaiting_review_badge_kpi_and_filter(client, user, other_user):
    t = make_task(
        user,
        po_ref="AWR-1",
        task_name="Review Needed",
        assignee_user=other_user,
        assigner_user=user,
        status=Task.Status.AWAITING_REVIEW,
        completion_request=Task.CompletionRequest.AWAITING,
        completion_requested_at=timezone.now(),
    )
    client.force_login(user)
    resp = client.get(reverse("tasks:dashboard"), {"status": Task.Status.AWAITING_REVIEW})
    assert resp.status_code == 200
    html = resp.content.decode()
    assert "badge-soft-awaiting" in html
    assert "Awaiting Review" in html
    assert t.task_name in html


@pytest.mark.django_db(transaction=True)
def test_migration_0004_preserves_open_awaiting_and_completed_tasks_and_reverses():
    executor = MigrationExecutor(connection)
    migrate_from = [("tasks", "0003_taskaction")]
    migrate_to = [("tasks", "0004_remove_task_completed_has_date_and_more")]

    executor.migrate(migrate_from)
    old_apps = executor.loader.project_state(migrate_from).apps
    UserModel = old_apps.get_model("accounts", "User")
    TaskModel = old_apps.get_model("tasks", "Task")

    u1 = UserModel.objects.create(email="pb1@example.com", full_name="PB One", password="x")
    u2 = UserModel.objects.create(email="pb2@example.com", full_name="PB Two", password="x")
    today = timezone.localdate()

    t_open = TaskModel.objects.create(
        po_ref="PB-OPEN",
        po_ref_norm="pb-open",
        task_name="Existing Open",
        task_name_norm="existing open",
        start_date=today,
        end_date=today + timedelta(days=2),
        status="pending",
        completion_request="none",
        assignee_user=u2,
        assigner_user=u1,
        created_by=u1,
    )
    t_await = TaskModel.objects.create(
        po_ref="PB-AWAIT",
        po_ref_norm="pb-await",
        task_name="Existing Awaiting",
        task_name_norm="existing awaiting",
        start_date=today,
        end_date=today + timedelta(days=2),
        status="pending",
        completion_request="awaiting",
        requested_at=timezone.now(),
        assignee_user=u2,
        assigner_user=u1,
        created_by=u1,
    )
    t_done = TaskModel.objects.create(
        po_ref="PB-DONE",
        po_ref_norm="pb-done",
        task_name="Existing Done",
        task_name_norm="existing done",
        start_date=today - timedelta(days=2),
        end_date=today,
        status="completed",
        completion_request="none",
        completed_on=today,
        assignee_user=u2,
        assigner_user=u1,
        created_by=u1,
    )

    executor.loader.build_graph()
    executor.migrate(migrate_to)
    new_apps = executor.loader.project_state(migrate_to).apps
    NewTask = new_apps.get_model("tasks", "Task")

    open_after = NewTask.objects.get(pk=t_open.pk)
    assert open_after.status == "in_progress"
    assert open_after.acknowledged_at == open_after.created_at

    await_after = NewTask.objects.get(pk=t_await.pk)
    assert await_after.status == "awaiting_review"
    assert await_after.completion_requested_at is not None

    done_after = NewTask.objects.get(pk=t_done.pk)
    assert done_after.status == "completed"
    assert done_after.completed_at is not None

    # Reverse and re-apply
    executor.loader.build_graph()
    executor.migrate(migrate_from)
    OldTask = executor.loader.project_state(migrate_from).apps.get_model("tasks", "Task")
    assert OldTask.objects.get(pk=t_open.pk).status == "pending"
    assert OldTask.objects.get(pk=t_await.pk).status == "pending"

    executor.loader.build_graph()
    executor.migrate(migrate_to)
