from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from tasks import permissions
from tasks.models import Task, TaskHistory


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
def create_task(user, data):
    """Create a Task and record its initial TaskHistory entry atomically."""
    task = Task.objects.create(
        po_ref=data["po_ref"],
        task_name=data["task_name"],
        start_date=data["start_date"],
        end_date=data["end_date"],
        details=data.get("details", ""),
        followup=data.get("followup", ""),
        priority=data["priority"],
        assignee_user=data.get("assignee_user"),
        assignee_name=data.get("assignee_name", ""),
        assigner_user=data.get("assigner_user"),
        assigner_name=data.get("assigner_name", ""),
        created_by=user,
    )
    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=f"{task.po_ref} - {task.task_name}"[:220],
        event=TaskHistory.Event.CREATED,
        actor=user,
        detail=snapshot(task),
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
def update_task(user, task_id, data):
    """Update an existing task if permitted and record field-level history diffs."""
    task = get_object_or_404(Task.objects.select_for_update(), pk=task_id)
    if not permissions.can_manage(user, task):
        raise PermissionDenied("You do not have permission to edit this task.")

    before = snapshot(task)
    old_assignee_user_id = task.assignee_user_id
    old_assignee_name = task.assignee_name
    old_assigner_user_id = task.assigner_user_id
    old_assigner_name = task.assigner_name

    new_assignee_user = data.get("assignee_user")
    new_assignee_name = (data.get("assignee_name") or "").strip()
    new_assigner_user = data.get("assigner_user")
    new_assigner_name = (data.get("assigner_name") or "").strip()

    task.po_ref = (data["po_ref"] or "").strip()
    task.task_name = (data["task_name"] or "").strip()
    task.start_date = data["start_date"]
    task.end_date = data["end_date"]
    task.details = (data.get("details") or "").strip()
    task.followup = (data.get("followup") or "").strip()
    task.priority = data["priority"]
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
    if assignee_changed and task.completion_request == Task.CompletionRequest.AWAITING:
        task.completion_request = Task.CompletionRequest.NONE
        task.completion_note = ""
        task.requested_at = None
        detail["note"] = "Completion request cancelled because the assignee changed."

    task.save()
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

    today = timezone.localdate()
    task.status = Task.Status.COMPLETED
    task.completed_on = today
    task.completion_request = Task.CompletionRequest.NONE
    task.save(update_fields=["status", "completed_on", "completion_request", "updated_at"])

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

    if (
        task.status != Task.Status.PENDING
        or task.completion_request != Task.CompletionRequest.NONE
    ):
        raise StateChanged("This task was already updated.")

    clean_note = (note or "").strip()
    if len(clean_note) > 300:
        raise ValidationError("Completion note must be 300 characters or fewer.")

    task.completion_request = Task.CompletionRequest.AWAITING
    task.completion_note = clean_note
    task.requested_at = timezone.now()
    task.save(
        update_fields=["completion_request", "completion_note", "requested_at", "updated_at"]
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

    if (
        task.status != Task.Status.PENDING
        or task.completion_request != Task.CompletionRequest.AWAITING
    ):
        raise StateChanged("This task was already updated.")

    today = timezone.localdate()
    task.status = Task.Status.COMPLETED
    task.completed_on = today
    task.completion_request = Task.CompletionRequest.NONE
    task.save(
        update_fields=["status", "completed_on", "completion_request", "updated_at"]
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
    """Reject an awaiting completion request with a required reason."""
    task = get_object_or_404(Task.objects.select_for_update(), pk=task_id)
    uid = getattr(user, "pk", None)

    if uid is None or task.assigner_user_id != uid:
        raise PermissionDenied("You do not have permission to reject this task.")

    if (
        task.status != Task.Status.PENDING
        or task.completion_request != Task.CompletionRequest.AWAITING
    ):
        raise StateChanged("This task was already updated.")

    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise ValidationError("Rejection reason is required.")
    if len(clean_reason) > 300:
        raise ValidationError("Rejection reason must be 300 characters or fewer.")

    cleared_note = task.completion_note
    task.completion_request = Task.CompletionRequest.NONE
    task.completion_note = ""
    task.requested_at = None
    task.save(
        update_fields=["completion_request", "completion_note", "requested_at", "updated_at"]
    )

    TaskHistory.objects.create(
        task_id=task.pk,
        task_label=f"{task.po_ref} - {task.task_name}"[:220],
        event=TaskHistory.Event.REJECTED,
        actor=user,
        detail={"reason": clean_reason, "note": cleared_note},
    )
    return task
