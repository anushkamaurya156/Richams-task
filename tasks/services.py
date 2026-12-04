from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from tasks import permissions
from tasks.deadlines import IST, set_deadline
from tasks.models import ACTION_BODY_MAX_LENGTH, Task, TaskAction, TaskHistory


class StateChanged(Exception):
    """Raised when a task's state changed concurrently before an action ran."""


def find_duplicates(task_name, exclude_id=None):
    """Return up to 10 newest tasks with the same normalized task name."""
    norm = (task_name or "").strip().lower()
    if not norm:
        return Task.objects.none()

    qs = (
        Task.objects.filter(task_name_norm=norm)
        .select_related("assignee_user", "assigner_user")
        .order_by("-created_at", "-id")
    )
    if exclude_id is not None:
        qs = qs.exclude(pk=exclude_id)
    return qs[:10]


def snapshot(task):
    """Return a JSON-serializable dict of a task's business fields for history."""
    return {
        "po_ref": task.po_ref,
        "task_name": task.task_name,
        "start_date": task.start_date.isoformat(),
        "end_date": task.end_date.isoformat(),
        "details": task.details,
        "followup": task.followup,
        "priority": task.priority,
        "assignee_display": task.assignee_display,
        "assigner_display": task.assigner_display,
    }


@transaction.atomic
def create_task(user, data, now=None):
    """Create a Task, initialize its priority deadline clock, and record TaskHistory."""
    ref_now = now or timezone.now()
    assignee_user = data.get("assignee_user")
    assigner_user = data.get("assigner_user")
    is_self = (
        assignee_user is not None
        and assigner_user is not None
        and assignee_user.pk == assigner_user.pk
    )
    is_manual_assignee = assignee_user is None
    auto_ack = is_self or is_manual_assignee
    task = Task(
        po_ref=data["po_ref"],
        task_name=data["task_name"],
        start_date=data.get("start_date") or ref_now.astimezone(IST).date(),
        details=data.get("details", ""),
        followup=data.get("followup", ""),
        priority=data["priority"],
        assignee_user=assignee_user,
        assignee_name=data.get("assignee_name", ""),
        assigner_user=assigner_user,
        assigner_name=data.get("assigner_name", ""),
        created_by=user,
        status=Task.Status.IN_PROGRESS if auto_ack else Task.Status.PENDING,
        acknowledged_at=ref_now if auto_ack else None,
    )
    set_deadline(task, started_at=ref_now)
    task.save()
    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=f"{task.po_ref} - {task.task_name}"[:220],
        event=TaskHistory.Event.CREATED,
        actor=user,
        detail=snapshot(task),
    )
    if is_manual_assignee:
        TaskAction.objects.create(
            task=task,
            author=user,
            kind=TaskAction.Kind.ACKNOWLEDGED,
            body="Task acknowledged (assignee is not an app user)",
        )
    initial_followup = (data.get("followup") or "").strip()
    if initial_followup:
        TaskAction.objects.create(
            task=task,
            author=user,
            kind=TaskAction.Kind.MESSAGE,
            body=initial_followup[:ACTION_BODY_MAX_LENGTH],
        )
    return task


_HISTORY_FIELD_LABELS = (
    ("po_ref", "PO/Ref"),
    ("task_name", "Task Name"),
    ("start_date", "Start Date"),
    ("end_date", "End Date"),
    ("details", "Details"),
    ("followup", "Latest Action / Follow-up"),
    ("priority", "Priority"),
    ("assignee_display", "Assignee"),
    ("assigner_display", "Assigned By"),
)


@transaction.atomic
def update_task(user, task_id, data, now=None):
    """Update an existing task if permitted and record field-level history diffs."""
    task = get_object_or_404(Task.objects.select_for_update(), pk=task_id)
    if not permissions.can_manage(user, task):
        raise PermissionDenied("You do not have permission to edit this task.")

    ref_now = now or timezone.now()
    before = snapshot(task)
    old_priority = task.priority
    old_priority_label = task.get_priority_display()
    old_assignee_user_id = task.assignee_user_id
    old_assignee_name = task.assignee_name
    old_assigner_user_id = task.assigner_user_id
    old_assigner_name = task.assigner_name

    new_assignee_user = data.get("assignee_user")
    new_assignee_name = (data.get("assignee_name") or "").strip()
    new_assigner_user = data.get("assigner_user")
    new_assigner_name = (data.get("assigner_name") or "").strip()

    new_priority = data["priority"]
    priority_changed = new_priority != old_priority
    if priority_changed:
        if task.status not in (Task.Status.PENDING, Task.Status.IN_PROGRESS):
            raise ValidationError("Priority can only be changed while the task is open.")
        if not permissions.can_change_priority(user, task):
            raise PermissionDenied("Only the assigner or an admin can change priority.")

    task.po_ref = (data["po_ref"] or "").strip()
    task.task_name = (data["task_name"] or "").strip()
    if data.get("start_date"):
        task.start_date = data["start_date"]
    task.details = (data.get("details") or "").strip()
    task.followup = (data.get("followup") or "").strip()
    task.priority = new_priority
    if priority_changed:
        set_deadline(task, started_at=ref_now)
    task.assignee_user = new_assignee_user
    task.assignee_name = new_assignee_name
    task.assigner_user = new_assigner_user
    task.assigner_name = new_assigner_name

    after = snapshot(task)
    changes = {}
    for key, label in _HISTORY_FIELD_LABELS:
        if before[key] != after[key]:
            changes[label] = [before[key], after[key]]

    assignee_changed = (
        old_assignee_user_id != task.assignee_user_id
        or old_assignee_name != task.assignee_name
    )
    assigner_changed = (
        old_assigner_user_id != task.assigner_user_id
        or old_assigner_name != task.assigner_name
    )

    if not changes and not assignee_changed and not assigner_changed:
        return task, False

    detail = {"changes": changes}
    if assignee_changed and task.status != Task.Status.COMPLETED:
        if task.completion_request == Task.CompletionRequest.AWAITING or task.status == Task.Status.AWAITING_REVIEW:
            task.completion_request = Task.CompletionRequest.NONE
            task.completion_note = ""
            task.requested_at = None
            task.completion_requested_at = None
            detail["note"] = "Completion request cancelled because the assignee changed."
        if task.is_self_assigned or task.assignee_user_id is None:
            task.status = Task.Status.IN_PROGRESS
            task.acknowledged_at = ref_now
        else:
            task.status = Task.Status.PENDING
            task.acknowledged_at = None

    task.save()
    if assignee_changed and task.status != Task.Status.COMPLETED:
        TaskAction.objects.create(
            task=task,
            author=user,
            kind=TaskAction.Kind.REASSIGNED,
            body=f"Reassigned to {task.assignee_display}"[:ACTION_BODY_MAX_LENGTH],
        )
        if task.assignee_user_id is None:
            TaskAction.objects.create(
                task=task,
                author=user,
                kind=TaskAction.Kind.ACKNOWLEDGED,
                body="Task acknowledged (assignee is not an app user)",
            )
    if priority_changed and task.due_at is not None:
        due_str = task.due_at.astimezone(IST).strftime("%a %d %b, %I:%M %p")
        new_priority_label = task.get_priority_display()
        TaskAction.objects.create(
            task=task,
            author=user,
            kind=TaskAction.Kind.PRIORITY_CHANGED,
            body=(
                f"Priority changed from {old_priority_label} to {new_priority_label}. "
                f"New due: {due_str}"
            )[:ACTION_BODY_MAX_LENGTH],
        )
    if "Latest Action / Follow-up" in changes and task.followup:
        TaskAction.objects.create(
            task=task,
            author=user,
            kind=TaskAction.Kind.MESSAGE,
            body=task.followup[:ACTION_BODY_MAX_LENGTH],
        )
    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=f"{task.po_ref} - {task.task_name}"[:220],
        event=TaskHistory.Event.EDITED,
        actor=user,
        detail=detail,
    )
    return task, True


@transaction.atomic
def delete_task(user, task_id):
    """Delete a task if permitted, preserving a deleted snapshot in TaskHistory."""
    task = get_object_or_404(Task.objects.select_for_update(), pk=task_id)
    if not permissions.can_manage(user, task):
        raise PermissionDenied("You do not have permission to delete this task.")

    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=f"{task.po_ref} - {task.task_name}"[:220],
        event=TaskHistory.Event.DELETED,
        actor=user,
        detail=snapshot(task),
    )
    task.delete()


@transaction.atomic
def acknowledge_task(user, task_id: int) -> Task:
    """Acknowledge a pending delegated task, moving it to In Progress."""
    task = get_object_or_404(Task.objects.select_for_update(), pk=task_id)
    uid = getattr(user, "pk", None)

    is_assignee_of_delegated = (
        uid is not None
        and task.assignee_user_id == uid
        and task.assigner_user_id is not None
        and task.assigner_user_id != uid
    )
    if not is_assignee_of_delegated:
        raise PermissionDenied("Only the assignee can acknowledge this task.")

    if task.status != Task.Status.PENDING:
        raise StateChanged("This task was already updated.")

    now = timezone.now()
    task.status = Task.Status.IN_PROGRESS
    task.acknowledged_at = now
    task.save(update_fields=["status", "acknowledged_at", "updated_at"])

    TaskAction.objects.create(
        task=task,
        author=user,
        kind=TaskAction.Kind.ACKNOWLEDGED,
        body="Task acknowledged",
    )
    return task


@transaction.atomic
def complete_task_directly(user, task_id):
    """Mark a task completed directly if permitted, or raise StateChanged if already completed."""
    task = get_object_or_404(Task.objects.select_for_update(), pk=task_id)

    if task.status == Task.Status.COMPLETED:
        uid = getattr(user, "pk", None)
        has_direct_role = uid is not None and (
            (task.assignee_user_id == uid and task.assigner_user_id in (None, uid))
            or (task.assigner_user_id == uid and task.assignee_user_id is None)
        )
        if not has_direct_role:
            raise PermissionDenied("You do not have permission to complete this task.")
        raise StateChanged("This task was already updated.")

    if not permissions.can_complete_directly(user, task):
        raise PermissionDenied("You do not have permission to complete this task.")

    now = timezone.now()
    today = timezone.localdate()
    task.status = Task.Status.COMPLETED
    task.completed_at = now
    task.completed_on = today
    task.completion_request = Task.CompletionRequest.NONE
    task.save(
        update_fields=["status", "completed_at", "completed_on", "completion_request", "updated_at"]
    )

    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=f"{task.po_ref} - {task.task_name}"[:220],
        event=TaskHistory.Event.COMPLETED,
        actor=user,
        detail={"via": "direct", "completed_on": today.isoformat()},
    )
    return task


@transaction.atomic
def request_completion(user, task_id, note=""):
    """Submit a completion request for a delegated task."""
    task = get_object_or_404(Task.objects.select_for_update(), pk=task_id)
    uid = getattr(user, "pk", None)

    is_assignee_of_delegated = (
        uid is not None
        and task.assignee_user_id == uid
        and task.assigner_user_id is not None
        and task.assigner_user_id != uid
    )
    if not is_assignee_of_delegated:
        raise PermissionDenied("You do not have permission to request completion for this task.")

    if task.status == Task.Status.PENDING:
        raise ValidationError("Please acknowledge the task before requesting completion.")

    if (
        task.status != Task.Status.IN_PROGRESS
        or task.completion_request != Task.CompletionRequest.NONE
    ):
        raise StateChanged("This task was already updated.")

    clean_note = (note or "").strip()
    if len(clean_note) > 300:
        raise ValidationError("Completion note must be 300 characters or fewer.")

    now = timezone.now()
    task.status = Task.Status.AWAITING_REVIEW
    task.completion_request = Task.CompletionRequest.AWAITING
    task.completion_note = clean_note
    task.requested_at = now
    task.completion_requested_at = now
    task.save(
        update_fields=[
            "status",
            "completion_request",
            "completion_note",
            "requested_at",
            "completion_requested_at",
            "updated_at",
        ]
    )

    action_body = (
        f"Please check the task: {clean_note}"
        if clean_note
        else "Please check the task"
    )
    TaskAction.objects.create(
        task=task,
        author=user,
        kind=TaskAction.Kind.COMPLETION_REQUESTED,
        body=action_body[:ACTION_BODY_MAX_LENGTH],
    )

    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=f"{task.po_ref} - {task.task_name}"[:220],
        event=TaskHistory.Event.COMPLETION_REQUESTED,
        actor=user,
        detail={"note": clean_note},
    )
    return task


@transaction.atomic
def approve_completion(user, task_id):
    """Approve an awaiting completion request and mark the task completed."""
    task = get_object_or_404(Task.objects.select_for_update(), pk=task_id)
    uid = getattr(user, "pk", None)

    if uid is None or task.assigner_user_id != uid:
        raise PermissionDenied("You do not have permission to approve this task.")

    if task.status != Task.Status.AWAITING_REVIEW:
        raise StateChanged("This task was already updated.")

    now = timezone.now()
    today = timezone.localdate()
    task.status = Task.Status.COMPLETED
    task.completed_at = now
    task.completed_on = today
    task.completion_request = Task.CompletionRequest.NONE
    task.save(
        update_fields=[
            "status",
            "completed_at",
            "completed_on",
            "completion_request",
            "updated_at",
        ]
    )

    TaskAction.objects.create(
        task=task,
        author=user,
        kind=TaskAction.Kind.APPROVED,
        body="Completion approved",
    )

    label = f"{task.po_ref} - {task.task_name}"[:220]
    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=label,
        event=TaskHistory.Event.APPROVED,
        actor=user,
        detail={},
    )
    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=label,
        event=TaskHistory.Event.COMPLETED,
        actor=user,
        detail={"via": "approval", "completed_on": today.isoformat()},
    )
    return task


@transaction.atomic
def reject_completion(user, task_id, reason):
    """Send back an awaiting completion request with a required reason."""
    task = get_object_or_404(Task.objects.select_for_update(), pk=task_id)
    uid = getattr(user, "pk", None)

    if uid is None or task.assigner_user_id != uid:
        raise PermissionDenied("You do not have permission to reject this task.")

    if task.status != Task.Status.AWAITING_REVIEW:
        raise StateChanged("This task was already updated.")

    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise ValidationError("Rejection reason is required.")
    if len(clean_reason) > 300:
        raise ValidationError("Rejection reason must be 300 characters or fewer.")

    cleared_note = task.completion_note
    task.status = Task.Status.IN_PROGRESS
    task.completion_request = Task.CompletionRequest.NONE
    task.completion_note = ""
    task.requested_at = None
    task.completion_requested_at = None
    task.save(
        update_fields=[
            "status",
            "completion_request",
            "completion_note",
            "requested_at",
            "completion_requested_at",
            "updated_at",
        ]
    )

    TaskAction.objects.create(
        task=task,
        author=user,
        kind=TaskAction.Kind.SENT_BACK,
        body=f"Sent back: {clean_reason}"[:ACTION_BODY_MAX_LENGTH],
    )

    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=f"{task.po_ref} - {task.task_name}"[:220],
        event=TaskHistory.Event.REJECTED,
        actor=user,
        detail={"reason": clean_reason, "note": cleared_note},
    )
    return task


def _validate_action_body(raw_body: str) -> str:
    clean = (raw_body or "").strip()
    if not clean:
        raise ValidationError("Message cannot be empty.")
    if len(clean) > ACTION_BODY_MAX_LENGTH:
        raise ValidationError(
            f"Message must be {ACTION_BODY_MAX_LENGTH} characters or fewer."
        )
    return clean


@transaction.atomic
def post_task_action(
    user,
    task_id: int,
    body: str,
    kind: str = TaskAction.Kind.MESSAGE,
) -> TaskAction:
    """Append a new TaskAction entry for a task if the user is authorized."""
    task = get_object_or_404(Task.objects.select_for_update(), pk=task_id)
    if not permissions.can_post_action(user, task):
        raise PermissionDenied("You do not have permission to post on this task.")

    clean_body = _validate_action_body(body)
    return TaskAction.objects.create(
        task=task,
        author=user,
        kind=kind,
        body=clean_body,
    )


@transaction.atomic
def edit_task_action(
    user,
    action_id: int,
    body: str,
    now=None,
) -> TaskAction:
    """Edit the user's own latest TaskAction within the allowed edit window."""
    action = get_object_or_404(
        TaskAction.objects.select_for_update().select_related("task"),
        pk=action_id,
    )
    latest_id = (
        TaskAction.objects.filter(task_id=action.task_id)
        .order_by("-created_at", "-id")
        .values_list("id", flat=True)
        .first()
    )
    ref_now = now or timezone.now()
    if not permissions.can_edit_action(user, action, latest_action_id=latest_id, now=ref_now):
        raise PermissionDenied("You can only edit your own latest message within 10 minutes.")

    clean_body = _validate_action_body(body)
    action.body = clean_body
    action.edited_at = ref_now
    action.save(update_fields=["body", "edited_at"])
    return action
