from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone

from tasks.deadlines import IST, NEAR_DEADLINE_FRACTION, set_deadline
from tasks.models import Task

User = get_user_model()


def make_user(email, full_name, staff=False):
    """Create and return an active user for tests."""
    return User.objects.create_user(
        email=email,
        password="StrongPassword123!",
        full_name=full_name,
        is_staff=staff,
    )


def make_task(created_by, **overrides):
    """Create and return a Task with sensible defaults."""
    now = timezone.now()
    today = now.astimezone(IST).date()
    defaults = {
        "po_ref": "PO-100",
        "task_name": "Sample Task",
        "start_date": today,
        "end_date": today + timedelta(days=5),
        "priority": Task.Priority.NORMAL,
        "created_by": created_by,
    }
    if "assignee_name" in overrides and "assignee_user" not in overrides:
        defaults["assignee_user"] = None
    elif "assignee_user" not in overrides:
        defaults["assignee_user"] = created_by

    if "assigner_name" in overrides and "assigner_user" not in overrides:
        defaults["assigner_user"] = None
    elif "assigner_user" not in overrides:
        defaults["assigner_user"] = created_by

    defaults.update(overrides)
    task = Task(**defaults)

    if "due_at" not in overrides:
        if "end_date" in overrides:
            started = defaults.get("clock_started_at") or now
            due = datetime.combine(task.end_date, time(23, 59, 59), tzinfo=IST)
            warn = due - timedelta(
                seconds=(due - started).total_seconds() * NEAR_DEADLINE_FRACTION
            )
            task.clock_started_at = started
            task.due_at = due
            task.warn_at = warn
        else:
            set_deadline(task, started_at=defaults.get("clock_started_at") or now)
    elif "warn_at" not in overrides:
        started = task.clock_started_at or now
        task.clock_started_at = started
        task.warn_at = task.due_at - timedelta(
            seconds=(task.due_at - started).total_seconds() * NEAR_DEADLINE_FRACTION
        )

    task.save()
    return task
