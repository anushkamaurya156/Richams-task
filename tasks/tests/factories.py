from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone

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
    today = timezone.localdate()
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
    return Task.objects.create(**defaults)
