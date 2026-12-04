from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.utils import timezone

from tasks.models import Task

IST = ZoneInfo("Asia/Kolkata")

NEAR_DEADLINE_FRACTION = 0.25

PRIORITY_WINDOWS_HOURS: dict[str, int] = {
    Task.Priority.URGENT: 8,
    Task.Priority.HIGH: 24,
    Task.Priority.NORMAL: 36,
    Task.Priority.LOW: 72,
}

DEADLINE_STATUSES = ("on_track", "near", "delayed", "on_time")

DEADLINE_LABELS: dict[str, str] = {
    "on_track": "On Track",
    "near": "Near Deadline",
    "delayed": "Delayed",
    "on_time": "On Time",
}

_FORTY_EIGHT_HOURS_SECONDS = 48 * 3600


def priority_window_hours(priority: str) -> int:
    """Return the clock window in hours for a Task.Priority value."""
    return PRIORITY_WINDOWS_HOURS.get(priority, PRIORITY_WINDOWS_HOURS[Task.Priority.NORMAL])


def set_deadline(task: Task, started_at: datetime | None = None) -> Task:
    """Set clock_started_at, due_at, warn_at, and derived IST end_date together."""
    start = started_at or timezone.now()
    if timezone.is_naive(start):
        start = timezone.make_aware(start, IST)

    hours = priority_window_hours(task.priority)
    window = timedelta(hours=hours)
    due = start + window
    window_seconds = window.total_seconds()
    warn = due if window_seconds <= 0 else due - timedelta(seconds=window_seconds * NEAR_DEADLINE_FRACTION)

    task.clock_started_at = start
    task.due_at = due
    task.warn_at = warn
    task.end_date = due.astimezone(IST).date()
    if task.start_date is None:
        task.start_date = start.astimezone(IST).date()
    return task


def format_duration_delta(delta: timedelta) -> str:
    """Format a positive or negative timedelta concisely (e.g. '5h 20m' or '2d 6h')."""
    total_seconds = max(0, int(abs(delta.total_seconds())))
    if total_seconds >= _FORTY_EIGHT_HOURS_SECONDS:
        days = total_seconds // 86400
        hours = (total_seconds % 86400) // 3600
        return f"{days}d {hours}h"
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    if hours > 0:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m"


def task_window_label(task: Task) -> str:
    """Return the clock window label for a task (e.g. '36 hrs' or '72 hrs')."""
    if task.clock_started_at and task.due_at:
        hours = round((task.due_at - task.clock_started_at).total_seconds() / 3600)
        if hours > 0:
            return f"{hours} hrs"
    return f"{priority_window_hours(task.priority)} hrs"


def compute_deadline_info(task: Task, now: datetime | None = None) -> dict[str, str]:
    """Compute deadline_status, label, and countdown text matching the DB annotation."""
    ref_now = now or timezone.now()
    due_at = task.due_at
    warn_at = task.warn_at

    if due_at is None or warn_at is None:
        return {"status": "on_track", "label": DEADLINE_LABELS["on_track"], "countdown": ""}

    if task.status in (Task.Status.AWAITING_REVIEW, Task.Status.COMPLETED):
        finished_at = task.completion_requested_at or task.completed_at or task.updated_at or ref_now
        if finished_at <= due_at:
            diff = due_at - finished_at
            return {
                "status": "on_time",
                "label": DEADLINE_LABELS["on_time"],
                "countdown": f"Completed {format_duration_delta(diff)} early",
            }
        diff = finished_at - due_at
        return {
            "status": "delayed",
            "label": DEADLINE_LABELS["delayed"],
            "countdown": f"Completed {format_duration_delta(diff)} late",
        }

    if ref_now > due_at:
        return {
            "status": "delayed",
            "label": DEADLINE_LABELS["delayed"],
            "countdown": f"Overdue by {format_duration_delta(ref_now - due_at)}",
        }
    if ref_now >= warn_at:
        return {
            "status": "near",
            "label": DEADLINE_LABELS["near"],
            "countdown": f"Due in {format_duration_delta(due_at - ref_now)}",
        }
    return {
        "status": "on_track",
        "label": DEADLINE_LABELS["on_track"],
        "countdown": f"Due in {format_duration_delta(due_at - ref_now)}",
    }
