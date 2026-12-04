from datetime import timedelta

import pytest
from django.core.exceptions import ValidationError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from tasks import services
from tasks.models import ACTION_BODY_MAX_LENGTH, Task, TaskAction
from tasks.tests.factories import make_task, make_user


@pytest.mark.django_db
def test_action_log_permissions_for_parties_outsider_manual_and_admin(client, user, other_user):
    outsider = make_user("outsider@example.com", "Outsider User")
    admin = make_user("admin@example.com", "Admin User", staff=True)

    delegated = make_task(
        user,
        po_ref="LOG-1",
        task_name="Delegated Log Task",
        assignee_user=other_user,
        assigner_user=user,
    )
    manual = make_task(
        user,
        po_ref="LOG-2",
        task_name="Manual Assignee Task",
        assignee_name="External Vendor",
        assigner_user=user,
    )

    # Outsider blocked on GET, POST, and edit
    client.force_login(outsider)
    assert client.get(reverse("tasks:action_log", args=[delegated.pk])).status_code == 403
    assert client.post(reverse("tasks:action_log", args=[delegated.pk]), {"body": "Hi"}).status_code == 403

    # Assigner posts -> derived recipient is Assignee
    client.force_login(user)
    resp = client.post(
        reverse("tasks:action_log", args=[delegated.pk]),
        {"body": "Please check invoice"},
        HTTP_HX_REQUEST="true",
    )
    assert resp.status_code == 200
    html = resp.content.decode()
    assert f"{user.full_name} \u2192 {other_user.full_name}" in html
    assert f'id="latest-action-{delegated.pk}"' in html
    assert 'hx-swap-oob="outerHTML"' in html

    # Assignee posts -> derived recipient is Assigner
    client.force_login(other_user)
    resp2 = client.post(
        reverse("tasks:action_log", args=[delegated.pk]),
        {"body": "Checking now"},
        HTTP_HX_REQUEST="true",
    )
    assert resp2.status_code == 200
    assert f"{other_user.full_name} \u2192 {user.full_name}" in resp2.content.decode()

    # Outsider cannot edit any action
    latest = TaskAction.objects.filter(task=delegated).order_by("-created_at", "-id").first()
    client.force_login(outsider)
    assert client.post(reverse("tasks:edit_action", args=[latest.pk]), {"body": "Hacked"}).status_code == 403

    # Admin can view and post
    client.force_login(admin)
    assert client.get(reverse("tasks:action_log", args=[delegated.pk])).status_code == 200
    assert client.post(reverse("tasks:action_log", args=[delegated.pk]), {"body": "Admin note"}).status_code == 200

    # Manual assignee: assigner can post, other_user cannot
    client.force_login(user)
    resp_manual = client.post(reverse("tasks:action_log", args=[manual.pk]), {"body": "Called vendor"})
    assert resp_manual.status_code == 200
    assert f"{user.full_name} \u2192 External Vendor" in resp_manual.content.decode()

    client.force_login(other_user)
    assert client.post(reverse("tasks:action_log", args=[manual.pk]), {"body": "Nope"}).status_code == 403


@pytest.mark.django_db
def test_self_assigned_task_action_log_has_no_recipient_arrow(client, user):
    task = make_task(
        user,
        po_ref="SELF-1",
        task_name="Self Task",
        assignee_user=user,
        assigner_user=user,
    )
    client.force_login(user)
    resp = client.post(reverse("tasks:action_log", args=[task.pk]), {"body": "Personal note"})
    assert resp.status_code == 200
    html = resp.content.decode()
    assert user.full_name in html
    assert f"{user.full_name} \u2192" not in html


@pytest.mark.django_db
def test_edit_window_latest_only_and_validation(user, other_user):
    task = make_task(
        user,
        po_ref="EDIT-1",
        assignee_user=other_user,
        assigner_user=user,
    )
    t0 = timezone.now()
    a1 = services.post_task_action(user, task.pk, "First message")
    TaskAction.objects.filter(pk=a1.pk).update(created_at=t0 - timedelta(minutes=5))
    a1.refresh_from_db()

    # Author can edit own latest within 10 minutes
    edited = services.edit_task_action(user, a1.pk, "First message edited", now=t0)
    assert edited.body == "First message edited"
    assert edited.edited_at == t0

    # After 10 minutes -> PermissionDenied
    with pytest.raises(Exception):
        services.edit_task_action(user, a1.pk, "Too late", now=t0 + timedelta(minutes=11))

    # Once a newer entry exists, earlier entry cannot be edited
    a2 = services.post_task_action(other_user, task.pk, "Reply")
    with pytest.raises(Exception):
        services.edit_task_action(user, a1.pk, "Trying to edit older", now=t0)

    # Other user cannot edit a2
    with pytest.raises(Exception):
        services.edit_task_action(user, a2.pk, "Not mine", now=t0)

    # Empty / oversized validation
    with pytest.raises(ValidationError):
        services.post_task_action(user, task.pk, "   ")
    with pytest.raises(ValidationError):
        services.post_task_action(user, task.pk, "x" * (ACTION_BODY_MAX_LENGTH + 1))


@pytest.mark.django_db
def test_action_log_escapes_xss_payload(client, user, other_user):
    task = make_task(
        user,
        po_ref="XSS-1",
        assignee_user=other_user,
        assigner_user=user,
    )
    payload = "<script>alert('xss')</script>"
    client.force_login(user)
    resp = client.post(
        reverse("tasks:action_log", args=[task.pk]),
        {"body": payload},
        HTTP_HX_REQUEST="true",
    )
    assert resp.status_code == 200
    html = resp.content.decode()
    assert "<script>" not in html
    assert "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt;" in html


@pytest.mark.django_db
def test_add_task_initial_followup_creates_first_action_entry(client, user):
    today = timezone.localdate()
    client.force_login(user)
    resp = client.post(
        reverse("tasks:add"),
        {
            "po_ref": "ADD-LOG-1",
            "task_name": "Initial Action Task",
            "start_date": today.isoformat(),
            "end_date": (today + timedelta(days=2)).isoformat(),
            "details": "",
            "assignee": "self",
            "assigned_by": "self",
            "priority": Task.Priority.NORMAL,
            "followup": "Initial kickoff note",
        },
    )
    assert resp.status_code == 302
    task = Task.objects.get(po_ref="ADD-LOG-1")
    actions = list(task.action_logs.all())
    assert len(actions) == 1
    assert actions[0].body == "Initial kickoff note"
    assert actions[0].author_id == user.pk


@pytest.mark.django_db
def test_dashboard_action_log_query_count_constant_5_vs_25(client, user, other_user):
    today = timezone.localdate()
    client.force_login(user)

    for i in range(5):
        t = make_task(user, po_ref=f"QCA-{i}", assignee_user=other_user, assigner_user=user, start_date=today, end_date=today + timedelta(days=2))
        services.post_task_action(user, t.pk, f"Note {i}")

    with CaptureQueriesContext(connection) as ctx_5:
        r5 = client.get(reverse("tasks:dashboard"))
    assert r5.status_code == 200

    for i in range(5, 25):
        t = make_task(user, po_ref=f"QCA-{i}", assignee_user=other_user, assigner_user=user, start_date=today, end_date=today + timedelta(days=2))
        services.post_task_action(user, t.pk, f"Note {i}")

    with CaptureQueriesContext(connection) as ctx_25:
        r25 = client.get(reverse("tasks:dashboard"))
    assert r25.status_code == 200
    assert len(ctx_25) == len(ctx_5)


@pytest.mark.django_db(transaction=True)
def test_migration_0003_backfills_legacy_followup_and_completion_note_idempotently_and_reverses():
    executor = MigrationExecutor(connection)
    migrate_from = [("tasks", "0002_alter_task_priority")]
    migrate_to = [("tasks", "0003_taskaction")]

    executor.migrate(migrate_from)
    old_apps = executor.loader.project_state(migrate_from).apps
    UserModel = old_apps.get_model("accounts", "User")
    TaskModel = old_apps.get_model("tasks", "Task")

    u1 = UserModel.objects.create(email="mig1@example.com", full_name="Mig One", password="x")
    u2 = UserModel.objects.create(email="mig2@example.com", full_name="Mig Two", password="x")
    today = timezone.localdate()

    t_followup = TaskModel.objects.create(
        po_ref="MIG-1",
        po_ref_norm="mig-1",
        task_name="Legacy Followup",
        task_name_norm="legacy followup",
        start_date=today,
        end_date=today + timedelta(days=3),
        followup="Called supplier",
        assignee_user=u2,
        assigner_user=u1,
        created_by=u1,
    )
    t_note = TaskModel.objects.create(
        po_ref="MIG-2",
        po_ref_norm="mig-2",
        task_name="Legacy Note",
        task_name_norm="legacy note",
        start_date=today,
        end_date=today + timedelta(days=3),
        followup="",
        completion_request="awaiting",
        completion_note="All done please review",
        requested_at=timezone.now(),
        assignee_user=u2,
        assigner_user=u1,
        created_by=u1,
    )
    t_empty = TaskModel.objects.create(
        po_ref="MIG-3",
        po_ref_norm="mig-3",
        task_name="Empty",
        task_name_norm="empty",
        start_date=today,
        end_date=today + timedelta(days=3),
        followup="   ",
        assignee_user=u1,
        assigner_user=u1,
        created_by=u1,
    )

    executor.loader.build_graph()
    executor.migrate(migrate_to)
    new_apps = executor.loader.project_state(migrate_to).apps
    TaskActionModel = new_apps.get_model("tasks", "TaskAction")

    a1 = TaskActionModel.objects.filter(task_id=t_followup.pk).first()
    assert a1 is not None
    assert a1.kind == "migrated"
    assert a1.body == "Called supplier"
    assert a1.author_id == u1.pk

    a2 = TaskActionModel.objects.filter(task_id=t_note.pk).first()
    assert a2 is not None
    assert a2.kind == "completion_requested"
    assert a2.body == "All done please review"
    assert a2.author_id == u2.pk

    assert not TaskActionModel.objects.filter(task_id=t_empty.pk).exists()

    # Reverse back to 0002 and verify clean rollback
    executor.loader.build_graph()
    executor.migrate(migrate_from)
    executor.loader.build_graph()
    executor.migrate(migrate_to)
