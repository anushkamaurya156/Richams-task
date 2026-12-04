from django.utils import timezone

from tasks.models import ACTION_EDIT_WINDOW, Task


def _user_pk(user):
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    return user.pk


def _is_admin(user) -> bool:
    return bool(user is not None and getattr(user, "is_authenticated", False) and getattr(user, "is_staff", False))


def can_view_action_log(user, task) -> bool:
    """Return True if user is the task's assigner, assignee, or an admin."""
    uid = _user_pk(user)
    if uid is None:
        return False
    if _is_admin(user):
        return True
    return task.assigner_user_id == uid or task.assignee_user_id == uid


def can_post_action(user, task) -> bool:
    """Return True if user may post a message in the task's action log."""
    return can_view_action_log(user, task)


def can_edit_action(user, action, latest_action_id=None, now=None) -> bool:
    """Return True if user may edit their own latest entry within the edit window."""
    uid = _user_pk(user)
    if uid is None or action.author_id != uid or action.is_system:
        return False
    if latest_action_id is not None and action.pk != latest_action_id:
        return False
    ref_now = now or timezone.now()
    return (ref_now - action.created_at) <= ACTION_EDIT_WINDOW


def can_manage(user, task):
    """Return True if user may edit or delete the task."""
    uid = _user_pk(user)
    if uid is None:
        return False
    return task.assigner_user_id == uid or (
        task.assignee_user_id == uid and task.assigner_user_id is None
    )


def can_change_priority(user, task) -> bool:
    """Return True if user (assigner or admin) may change priority on an open task."""
    uid = _user_pk(user)
    if uid is None or task.status not in (Task.Status.PENDING, Task.Status.IN_PROGRESS):
        return False
    if _is_admin(user):
        return True
    return task.assigner_user_id == uid or (
        task.assignee_user_id == uid and task.assigner_user_id is None
    )


def can_acknowledge(user, task) -> bool:
    """Return True if the assignee may acknowledge a pending delegated task."""
    uid = _user_pk(user)
    if uid is None:
        return False
    return (
        task.status == Task.Status.PENDING
        and task.assignee_user_id == uid
        and task.assigner_user_id is not None
        and task.assigner_user_id != uid
    )


def can_complete_directly(user, task):
    """Return True if user may mark the task completed without approval."""
    uid = _user_pk(user)
    if uid is None:
        return False
    if task.status not in (Task.Status.PENDING, Task.Status.IN_PROGRESS):
        return False
    return (
        task.assignee_user_id == uid and task.assigner_user_id in (None, uid)
    ) or (
        task.assigner_user_id == uid and task.assignee_user_id is None
    )


def can_request_completion(user, task):
    """Return True if user may submit a completion request for an acknowledged task."""
    uid = _user_pk(user)
    if uid is None:
        return False
    return (
        task.status == Task.Status.IN_PROGRESS
        and task.completion_request == Task.CompletionRequest.NONE
        and task.assignee_user_id == uid
        and task.assigner_user_id is not None
        and task.assigner_user_id != uid
    )


def can_decide(user, task):
    """Return True if user may approve or send back an awaiting completion request."""
    uid = _user_pk(user)
    if uid is None:
        return False
    return (
        task.status == Task.Status.AWAITING_REVIEW
        and task.assigner_user_id == uid
    )


def actions_for(user, task):
    """Return a dict of action booleans derived only from the permission helpers."""
    manage = can_manage(user, task)
    decide = can_decide(user, task)
    return {
        "edit": manage,
        "delete": manage,
        "acknowledge": can_acknowledge(user, task),
        "complete": can_complete_directly(user, task),
        "request": can_request_completion(user, task),
        "approve": decide,
        "reject": decide,
    }
