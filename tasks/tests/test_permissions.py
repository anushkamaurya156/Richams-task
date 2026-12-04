from datetime import timedelta

import pytest
from django.contrib.auth.models import AnonymousUser
from django.utils import timezone

from tasks.models import Task
from tasks.permissions import (
    can_complete_directly,
    can_decide,
    can_manage,
    can_request_completion,
)
from tasks.tests.factories import make_task, make_user


@pytest.mark.django_db
@pytest.mark.parametrize(
    "role,state,expected",
    [
        # (can_manage, can_complete_directly, can_request_completion, can_decide)
        # 1. Assigner only (assignee=other, assigner=user)
        ("assigner_only", "pending", (True, False, False, False)),
        ("assigner_only", "awaiting", (True, False, False, True)),
        ("assigner_only", "completed", (True, False, False, False)),
        # 2. Assignee only (assignee=user, assigner=other)
        ("assignee_only", "pending", (False, False, False, False)),
        ("assignee_only", "in_progress", (False, False, True, False)),
        ("assignee_only", "awaiting", (False, False, False, False)),
        ("assignee_only", "completed", (False, False, False, False)),
        # 3. Both (assignee=user, assigner=user)
        ("both", "pending", (True, True, False, False)),
        ("both", "awaiting", (True, False, False, True)),
        ("both", "completed", (True, False, False, False)),
        # 4. Neither (assignee=other, assigner=other)
        ("neither", "pending", (False, False, False, False)),
        ("neither", "awaiting", (False, False, False, False)),
        ("neither", "completed", (False, False, False, False)),
        # 5. Assignee=user, assigner=manual
        ("assignee_manual_assigner", "pending", (True, True, False, False)),
        ("assignee_manual_assigner", "awaiting", (True, False, False, False)),
        ("assignee_manual_assigner", "completed", (True, False, False, False)),
        # 6. Assignee=manual, assigner=user
        ("manual_assignee_user_assigner", "pending", (True, True, False, False)),
        ("manual_assignee_user_assigner", "awaiting", (True, False, False, True)),
        ("manual_assignee_user_assigner", "completed", (True, False, False, False)),
        # 7. Assignee=other, assigner=manual
        ("other_manual_assigner", "pending", (False, False, False, False)),
        ("other_manual_assigner", "awaiting", (False, False, False, False)),
        ("other_manual_assigner", "completed", (False, False, False, False)),
        # 8. Assignee=manual, assigner=other
        ("manual_assignee_other_assigner", "pending", (False, False, False, False)),
        ("manual_assignee_other_assigner", "awaiting", (False, False, False, False)),
        ("manual_assignee_other_assigner", "completed", (False, False, False, False)),
    ],
)
def test_permission_truth_table(django_assert_num_queries, role, state, expected):
    user = make_user("perm_u@example.com", "Perm User")
    other = make_user("perm_o@example.com", "Other User")
    today = timezone.localdate()

    role_kwargs = {
        "assigner_only": {"assignee_user": other, "assigner_user": user},
        "assignee_only": {"assignee_user": user, "assigner_user": other},
        "both": {"assignee_user": user, "assigner_user": user},
        "neither": {"assignee_user": other, "assigner_user": other},
        "assignee_manual_assigner": {
            "assignee_user": user,
            "assigner_user": None,
            "assigner_name": "External Boss",
        },
        "manual_assignee_user_assigner": {
            "assignee_user": None,
            "assignee_name": "External Worker",
            "assigner_user": user,
        },
        "other_manual_assigner": {
            "assignee_user": other,
            "assigner_user": None,
            "assigner_name": "External Boss",
        },
        "manual_assignee_other_assigner": {
            "assignee_user": None,
            "assignee_name": "External Worker",
            "assigner_user": other,
        },
    }[role]

    state_kwargs = {
        "pending": {
            "status": Task.Status.PENDING,
            "completion_request": Task.CompletionRequest.NONE,
            "completed_on": None,
        },
        "in_progress": {
            "status": Task.Status.IN_PROGRESS,
            "acknowledged_at": timezone.now(),
            "completion_request": Task.CompletionRequest.NONE,
            "completed_on": None,
        },
        "awaiting": {
            "status": Task.Status.AWAITING_REVIEW,
            "completion_request": Task.CompletionRequest.AWAITING,
            "requested_at": timezone.now(),
            "completed_on": None,
        },
        "completed": {
            "status": Task.Status.COMPLETED,
            "completion_request": Task.CompletionRequest.NONE,
            "completed_on": today - timedelta(days=1),
        },
    }[state]

    task = make_task(created_by=user, **role_kwargs, **state_kwargs)
    # Re-fetch without select_related to prove zero DB queries are issued.
    task = Task.objects.get(pk=task.pk)

    with django_assert_num_queries(0):
        actual = (
            can_manage(user, task),
            can_complete_directly(user, task),
            can_request_completion(user, task),
            can_decide(user, task),
        )
    assert actual == expected


@pytest.mark.django_db
def test_staff_user_has_no_extra_task_permissions():
    staff = make_user("staff_perm@example.com", "Staff User", staff=True)
    other = make_user("other_perm@example.com", "Other User")
    task = make_task(created_by=other, assignee_user=other, assigner_user=other)

    assert can_manage(staff, task) is False
    assert can_complete_directly(staff, task) is False
    assert can_request_completion(staff, task) is False
    assert can_decide(staff, task) is False


@pytest.mark.django_db
def test_anonymous_and_none_user_denied():
    owner = make_user("anon_owner@example.com", "Owner")
    task = make_task(created_by=owner, assignee_user=owner, assigner_user=owner)

    for bad_user in (None, AnonymousUser()):
        assert can_manage(bad_user, task) is False
        assert can_complete_directly(bad_user, task) is False
        assert can_request_completion(bad_user, task) is False
        assert can_decide(bad_user, task) is False
