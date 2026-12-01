from django.db import transaction

from tasks.models import Task, TaskHistory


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
