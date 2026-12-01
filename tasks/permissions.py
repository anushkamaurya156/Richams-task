from tasks.models import Task


def _user_pk(user):
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    return user.pk


def can_manage(user, task):
    """Return True if user may edit or delete the task."""
    uid = _user_pk(user)
    if uid is None:
        return False
    return task.assigner_user_id == uid or (
        task.assignee_user_id == uid and task.assigner_user_id is None
    )


def can_complete_directly(user, task):
    """Return True if user may mark the task completed without approval."""
    uid = _user_pk(user)
    if uid is None:
        return False
    if task.status != Task.Status.PENDING:
        return False
    return (
        task.assignee_user_id == uid and task.assigner_user_id in (None, uid)
    ) or (
        task.assigner_user_id == uid and task.assignee_user_id is None
    )


def can_request_completion(user, task):
    """Return True if user may submit a completion request for the task."""
    uid = _user_pk(user)
    if uid is None:
        return False
    return (
        task.status == Task.Status.PENDING
        and task.completion_request == Task.CompletionRequest.NONE
        and task.assignee_user_id == uid
        and task.assigner_user_id is not None
        and task.assigner_user_id != uid
    )


def can_decide(user, task):
    """Return True if user may approve or reject a pending completion request."""
    uid = _user_pk(user)
    if uid is None:
        return False
    return (
        task.status == Task.Status.PENDING
        and task.completion_request == Task.CompletionRequest.AWAITING
        and task.assigner_user_id == uid
    )


def actions_for(user, task):
    """Return a dict of action booleans derived only from the four permission helpers."""
    manage = can_manage(user, task)
    decide = can_decide(user, task)
    return {
        "edit": manage,
        "delete": manage,
        "complete": can_complete_directly(user, task),
        "request": can_request_completion(user, task),
        "approve": decide,
        "reject": decide,
    }
