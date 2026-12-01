import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from tasks.selectors import (
    assigned_by_me_qs,
    assigned_to_me_qs,
    dashboard_qs,
    my_work_qs,
)
from tasks.tests.factories import make_task, make_user


@pytest.mark.django_db
@pytest.mark.parametrize(
    "assignee_role,assigner_role,a_views,b_views",
    [
        ("A", "A", {"my_work"}, set()),
        ("A", "B", {"assigned_to_me"}, {"assigned_by_me"}),
        ("B", "A", {"assigned_by_me"}, {"assigned_to_me"}),
        ("B", "B", set(), {"my_work"}),
        ("A", "manual", {"my_work"}, set()),
        ("manual", "A", {"assigned_by_me"}, set()),
        ("B", "manual", set(), {"my_work"}),
        ("manual", "B", set(), {"assigned_by_me"}),
        ("manual", "manual", set(), set()),
    ],
)
def test_view_membership_matrix(assignee_role, assigner_role, a_views, b_views):
    a = make_user("ma@example.com", "User A")
    b = make_user("mb@example.com", "User B")

    role_map = {"A": a, "B": b, "manual": None}
    assignee_user = role_map[assignee_role]
    assigner_user = role_map[assigner_role]

    task = make_task(
        a,
        po_ref=f"{assignee_role}-{assigner_role}",
        assignee_user=assignee_user,
        assignee_name="Manual Worker" if assignee_user is None else "",
        assigner_user=assigner_user,
        assigner_name="Manual Boss" if assigner_user is None else "",
    )

    assert dashboard_qs().filter(pk=task.pk).exists() is True

    a_actual = set()
    if my_work_qs(a).filter(pk=task.pk).exists():
        a_actual.add("my_work")
    if assigned_to_me_qs(a).filter(pk=task.pk).exists():
        a_actual.add("assigned_to_me")
    if assigned_by_me_qs(a).filter(pk=task.pk).exists():
        a_actual.add("assigned_by_me")
    assert a_actual == a_views

    b_actual = set()
    if my_work_qs(b).filter(pk=task.pk).exists():
        b_actual.add("my_work")
    if assigned_to_me_qs(b).filter(pk=task.pk).exists():
        b_actual.add("assigned_to_me")
    if assigned_by_me_qs(b).filter(pk=task.pk).exists():
        b_actual.add("assigned_by_me")
    assert b_actual == b_views


@pytest.mark.django_db
def test_dashboard_qs_constant_query_count():
    a = make_user("qa@example.com", "Query A")
    b = make_user("qb@example.com", "Query B")

    for i in range(5):
        make_task(a, po_ref=f"Q-{i}", assignee_user=a, assigner_user=b)

    with CaptureQueriesContext(connection) as ctx_5:
        rows_5 = [(t.assignee_display, t.assigner_display) for t in dashboard_qs()]
    assert len(rows_5) == 5

    for i in range(5, 30):
        make_task(
            a,
            po_ref=f"Q-{i}",
            assignee_user=b if i % 2 == 0 else None,
            assignee_name="" if i % 2 == 0 else f"Ext {i}",
            assigner_user=a,
        )

    with CaptureQueriesContext(connection) as ctx_30:
        rows_30 = [(t.assignee_display, t.assigner_display) for t in dashboard_qs()]
    assert len(rows_30) == 30
    assert len(ctx_30) == len(ctx_5)
