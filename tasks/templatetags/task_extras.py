from datetime import date

from django import template

from tasks import permissions
from tasks.models import Task, TaskAction, TaskHistory

register = template.Library()

_DATE_FIELD_LABELS = {"Start Date", "End Date"}

_ORDERED_FIELD_LABELS = (
    "PO/Ref",
    "Task Name",
    "Start Date",
    "End Date",
    "Details",
    "Assignee",
    "Assigned By",
    "Priority",
    "Latest Action / Follow-up",
)


def _format_iso_date(value):
    """Format an ISO YYYY-MM-DD string as 'd M Y', returning the original on failure."""
    if not isinstance(value, str):
        return "" if value is None else str(value)
    try:
        return date.fromisoformat(value).strftime("%d %b %Y")
    except ValueError:
        return value


def _format_field_value(label, value):
    if value is None or value == "":
        return "(empty)"
    if label in _DATE_FIELD_LABELS:
        return _format_iso_date(value)
    return str(value)


@register.filter
def format_history(entry):
    """Return plain-data display fields for a TaskHistory row (never HTML/safe)."""
    detail = entry.detail if isinstance(entry.detail, dict) else {}
    event = entry.event

    if event == TaskHistory.Event.CREATED:
        return {"label": "Task created", "lines": [], "note": ""}

    if event == TaskHistory.Event.EDITED:
        changes = detail.get("changes") or {}
        lines = []
        seen = set()
        for label in _ORDERED_FIELD_LABELS:
            if label in changes and isinstance(changes[label], (list, tuple)) and len(changes[label]) == 2:
                old_val, new_val = changes[label]
                lines.append(
                    f"{label}: {_format_field_value(label, old_val)} -> {_format_field_value(label, new_val)}"
                )
                seen.add(label)
        for label, vals in changes.items():
            if label not in seen and isinstance(vals, (list, tuple)) and len(vals) == 2:
                old_val, new_val = vals
                lines.append(
                    f"{label}: {_format_field_value(label, old_val)} -> {_format_field_value(label, new_val)}"
                )
        return {
            "label": "Task edited",
            "lines": lines,
            "note": str(detail.get("note") or ""),
        }

    if event == TaskHistory.Event.COMPLETION_REQUESTED:
        return {
            "label": "Completion requested",
            "lines": [],
            "note": str(detail.get("note") or ""),
        }

    if event == TaskHistory.Event.APPROVED:
        return {"label": "Completion approved", "lines": [], "note": ""}

    if event == TaskHistory.Event.REJECTED:
        reason = str(detail.get("reason") or "")
        lines = [f"Reason: {reason}"] if reason else []
        return {"label": "Completion rejected", "lines": lines, "note": ""}

    if event == TaskHistory.Event.COMPLETED:
        completed_on = _format_iso_date(detail.get("completed_on") or "")
        label = (
            f"Marked completed on {completed_on}"
            if completed_on
            else "Marked completed"
        )
        return {"label": label, "lines": [], "note": ""}

    if event == TaskHistory.Event.DELETED:
        return {"label": "Task deleted", "lines": [], "note": ""}

    return {"label": entry.get_event_display(), "lines": [], "note": ""}


@register.filter
def is_rejected(task):
    """Return True if an open task's latest workflow event was a rejection."""
    return (
        getattr(task, "status", None) in (Task.Status.PENDING, Task.Status.IN_PROGRESS)
        and getattr(task, "completion_request", None) == Task.CompletionRequest.NONE
        and getattr(task, "latest_workflow_event", None) == TaskHistory.Event.REJECTED
    )


@register.filter
def rejection_reason(task):
    """Return the latest rejection reason if the task is currently in a rejected state."""
    if not is_rejected(task):
        return ""
    detail = getattr(task, "latest_workflow_detail", None)
    if isinstance(detail, dict):
        return str(detail.get("reason") or "")
    return ""


@register.filter
def latest_action_meta(task):
    """Return display dict for a task's annotated latest TaskAction without extra queries."""
    body = getattr(task, "latest_action_body", None)
    if not body:
        return None

    kind = getattr(task, "latest_action_kind", None)
    author_id = getattr(task, "latest_action_author_id", None)
    author_name = getattr(task, "latest_action_author_name", None)

    if author_id is None or kind in TaskAction.SYSTEM_KINDS:
        who_label = "System"
    else:
        base_author = author_name or "Unknown"
        recipient = task.recipient_for_author_id(author_id)
        who_label = f"{base_author} \u2192 {recipient}" if recipient else base_author

    return {
        "body": body,
        "who": who_label,
        "created_at": getattr(task, "latest_action_created_at", None),
        "edited": bool(getattr(task, "latest_action_edited_at", None)),
    }


@register.filter
def can_view_log(task, user):
    """Return True if user may open and post to the task's action log."""
    return permissions.can_view_action_log(user, task)


_PRIORITY_BADGE_LABELS = Task.Priority.badge_labels()


@register.filter
def priority_badge_label(priority: str) -> str:
    """Return 'ShortName · hint' label from Task.Priority."""
    return _PRIORITY_BADGE_LABELS.get(priority, str(priority or ""))


@register.filter
def deadline_countdown(task) -> str:
    """Return server-rendered countdown text for a task's deadline."""
    return task.deadline_info().get("countdown", "")
