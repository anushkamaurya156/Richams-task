from datetime import date, timedelta

import pytest
from django.http import QueryDict
from django.utils import timezone

from tasks.models import Task
from tasks.selectors import (
    TaskFilters,
    apply_filters,
    apply_search,
    apply_sort,
    compute_kpis,
    dashboard_qs,
    parse_filters,
    task_list,
)
from tasks.tests.factories import make_task, make_user


@pytest.mark.django_db
@pytest.mark.parametrize(
    "status,hours_offset,finished_hours_offset,expected_deadline",
    [
        (Task.Status.IN_PROGRESS, -1, None, "delayed"),
        (Task.Status.IN_PROGRESS, 0, None, "near"),
        (Task.Status.IN_PROGRESS, 5, None, "near"),
        (Task.Status.IN_PROGRESS, 20, None, "on_track"),
        (Task.Status.COMPLETED, 0, 0, "on_time"),
        (Task.Status.COMPLETED, 0, 1, "delayed"),
        (Task.Status.COMPLETED, 0, -2, "on_time"),
    ],
)
def test_deadline_status_boundaries(status, hours_offset, finished_hours_offset, expected_deadline):
    u = make_user("dl@example.com", "Deadline User")
    ref_now = timezone.now()
    due = ref_now + timedelta(hours=hours_offset)
    started = due - timedelta(hours=36)
    warn = due - timedelta(hours=9)
    completed_at = (due + timedelta(hours=finished_hours_offset)) if finished_hours_offset is not None else None

    task = make_task(
        u,
        po_ref="DL-1",
        clock_started_at=started,
        due_at=due,
        warn_at=warn,
        status=status,
        completed_at=completed_at,
        completed_on=completed_at.date() if completed_at else None,
    )
    annotated = dashboard_qs(now=ref_now).get(pk=task.pk)
    assert annotated.deadline_status == expected_deadline


@pytest.mark.django_db
def test_kpis_empty_queryset_returns_all_zeros():
    today = date(2026, 6, 10)
    empty_kpis = compute_kpis(dashboard_qs(today=today))
    assert empty_kpis == {
        "total": 0,
        "pending": 0,
        "in_progress": 0,
        "awaiting_review": 0,
        "completed": 0,
        "on_track": 0,
        "near": 0,
        "delayed": 0,
        "on_time": 0,
        "urgent": 0,
        "high": 0,
        "normal": 0,
        "low": 0,
    }
    assert all(type(v) is int for v in empty_kpis.values())


@pytest.mark.django_db
def test_kpis_totals_and_identities():
    u = make_user("kpi@example.com", "KPI User")
    today = date(2026, 6, 10)

    make_task(u, po_ref="K1", start_date=today, end_date=today + timedelta(days=10), priority=Task.Priority.HIGH)
    make_task(u, po_ref="K2", start_date=today, end_date=today + timedelta(days=1), priority=Task.Priority.NORMAL)
    make_task(u, po_ref="K3", start_date=today - timedelta(days=5), end_date=today - timedelta(days=1), priority=Task.Priority.LOW)
    make_task(
        u,
        po_ref="K4",
        start_date=today - timedelta(days=5),
        end_date=today,
        priority=Task.Priority.HIGH,
        status=Task.Status.COMPLETED,
        completed_on=today,
    )

    res = task_list(dashboard_qs(today=today), u, QueryDict(""), today=today)
    k = res.kpis
    assert k["total"] == 4
    assert k["pending"] == 3
    assert k["completed"] == 1
    assert k["on_track"] + k["near"] + k["delayed"] + k["on_time"] == k["total"]
    assert k["pending"] + k["completed"] == k["total"]
    assert k["high"] + k["normal"] + k["low"] == k["total"]


@pytest.mark.django_db
def test_kpis_change_with_filters_and_not_with_search():
    u = make_user("kpi2@example.com", "KPI Two")
    today = date(2026, 6, 10)

    make_task(u, po_ref="ALPHA", start_date=today, end_date=today + timedelta(days=10), priority=Task.Priority.HIGH)
    make_task(u, po_ref="BETA", start_date=today, end_date=today + timedelta(days=1), priority=Task.Priority.NORMAL)

    res_all = task_list(dashboard_qs(today=today), u, QueryDict(""), today=today)
    res_search = task_list(dashboard_qs(today=today), u, QueryDict("q=ALPHA"), today=today)
    assert res_search.kpis == res_all.kpis
    assert res_search.queryset.count() == 1

    res_filtered = task_list(dashboard_qs(today=today), u, QueryDict("priority=high"), today=today)
    assert res_filtered.kpis["total"] == 1
    assert res_filtered.kpis["high"] == 1
    assert res_filtered.kpis["normal"] == 0


@pytest.mark.django_db
@pytest.mark.parametrize(
    "task_start,task_end,win_from,win_to,should_match",
    [
        (date(2026, 6, 12), date(2026, 6, 15), date(2026, 6, 10), date(2026, 6, 20), True),   # inside
        (date(2026, 6, 5), date(2026, 6, 12), date(2026, 6, 10), date(2026, 6, 20), True),    # starts before
        (date(2026, 6, 18), date(2026, 6, 25), date(2026, 6, 10), date(2026, 6, 20), True),   # ends after
        (date(2026, 6, 1), date(2026, 6, 30), date(2026, 6, 10), date(2026, 6, 20), True),    # spans window
        (date(2026, 6, 1), date(2026, 6, 9), date(2026, 6, 10), date(2026, 6, 20), False),    # entirely before
        (date(2026, 6, 21), date(2026, 6, 28), date(2026, 6, 10), date(2026, 6, 20), False),  # entirely after
        (date(2026, 6, 1), date(2026, 6, 10), date(2026, 6, 10), date(2026, 6, 20), True),    # equal boundary end==from
        (date(2026, 6, 20), date(2026, 6, 25), date(2026, 6, 10), date(2026, 6, 20), True),   # equal boundary start==to
        (date(2026, 6, 1), date(2026, 6, 9), date(2026, 6, 10), None, False),                 # one-sided from only (before)
        (date(2026, 6, 21), date(2026, 6, 28), date(2026, 6, 10), None, True),                 # one-sided from only (after)
        (date(2026, 6, 1), date(2026, 6, 9), None, date(2026, 6, 20), True),                  # one-sided to only (before)
        (date(2026, 6, 21), date(2026, 6, 28), None, date(2026, 6, 20), False),               # one-sided to only (after)
        (date(2026, 6, 1), date(2026, 6, 30), date(2026, 6, 20), date(2026, 6, 10), False),   # from > to
    ],
)
def test_date_window_overlap_cases(task_start, task_end, win_from, win_to, should_match):
    u = make_user("win@example.com", "Window User")
    task = make_task(u, po_ref="WIN", start_date=task_start, end_date=task_end)
    qs = dashboard_qs(today=date(2026, 6, 1))
    filtered = apply_filters(qs, TaskFilters(date_from=win_from, date_to=win_to), u)
    assert filtered.filter(pk=task.pk).exists() is should_match


@pytest.mark.parametrize(
    "query_str",
    [
        "date_from=not-a-date",
        "date_to=2026-99-99",
        "status=bogus",
        "deadline=nope",
        "priority=critical",
        "assignee=-5",
        "assigned_by=abc",
        "awaiting=maybe",
    ],
)
def test_parse_filters_invalid_params_fall_back_to_defaults(query_str):
    assert parse_filters(QueryDict(query_str)) == TaskFilters()


@pytest.mark.django_db
def test_filter_combinations():
    u1 = make_user("f1@example.com", "Filter One")
    u2 = make_user("f2@example.com", "Filter Two")
    today = date(2026, 6, 10)

    ref_now = timezone.now()
    t1 = make_task(
        u1,
        po_ref="MATCH",
        assignee_user=u1,
        assigner_user=u2,
        priority=Task.Priority.HIGH,
        status=Task.Status.AWAITING_REVIEW,
        completion_request=Task.CompletionRequest.AWAITING,
        clock_started_at=ref_now - timedelta(hours=20),
        due_at=ref_now + timedelta(hours=4),
        warn_at=ref_now - timedelta(hours=2),
    )
    make_task(
        u1,
        po_ref="NOPE",
        assignee_user=u2,
        assigner_user=u1,
        priority=Task.Priority.HIGH,
        status=Task.Status.PENDING,
    )

    qd = QueryDict(
        f"status=awaiting_review&deadline=on_time&priority=high&assignee=me&assigned_by={u2.pk}&awaiting=1"
    )
    filters = parse_filters(qd)
    res = apply_filters(dashboard_qs(now=ref_now), filters, u1)
    assert list(res.values_list("pk", flat=True)) == [t1.pk]


@pytest.mark.django_db
@pytest.mark.parametrize(
    "query,expected_refs",
    [
        ("priya crane", ["PO-901"]),
        ("vikram PO-901", ["PO-901"]),
        ("raju supervisor", ["PO-902"]),
        ("dock CEMENT", []),
        ("steel delivery", ["PO-901"]),
    ],
)
def test_search_multi_token_and_names(query, expected_refs):
    u1 = make_user("s1@example.com", "Priya Kapoor")
    u2 = make_user("s2@example.com", "Vikram Singh")
    today = date(2026, 6, 10)

    make_task(
        u1,
        po_ref="PO-901",
        task_name="Steel Pipe Delivery",
        details="Urgent dock gate 4",
        followup="Confirm crane",
        assignee_user=u1,
        assigner_user=u2,
        start_date=today,
        end_date=today + timedelta(days=2),
    )
    make_task(
        u1,
        po_ref="PO-902",
        task_name="Cement Bag Unload",
        assignee_user=None,
        assignee_name="Raju Contractor",
        assigner_user=None,
        assigner_name="Site Supervisor",
        start_date=today,
        end_date=today + timedelta(days=2),
    )

    qs = dashboard_qs(today=today)
    refs = list(apply_search(qs, query).values_list("po_ref", flat=True))
    assert refs == expected_refs


@pytest.mark.django_db
@pytest.mark.parametrize(
    "sort_key,direction,expected_order",
    [
        ("po_ref", "asc", ["PO-A", "PO-B", "PO-C"]),
        ("po_ref", "desc", ["PO-C", "PO-B", "PO-A"]),
        ("task_name", "asc", ["PO-A", "PO-B", "PO-C"]),
        ("task_name", "desc", ["PO-C", "PO-B", "PO-A"]),
        ("start_date", "asc", ["PO-A", "PO-C", "PO-B"]),
        ("start_date", "desc", ["PO-B", "PO-C", "PO-A"]),
        ("end_date", "asc", ["PO-B", "PO-C", "PO-A"]),
        ("end_date", "desc", ["PO-A", "PO-C", "PO-B"]),
        ("duration", "asc", ["PO-B", "PO-C", "PO-A"]),
        ("duration", "desc", ["PO-A", "PO-C", "PO-B"]),
        ("assignee", "asc", ["PO-A", "PO-C", "PO-B"]),
        ("assignee", "desc", ["PO-B", "PO-C", "PO-A"]),
        ("assigned_by", "asc", ["PO-C", "PO-B", "PO-A"]),
        ("assigned_by", "desc", ["PO-A", "PO-B", "PO-C"]),
        ("priority", "asc", ["PO-B", "PO-C", "PO-A"]),
        ("priority", "desc", ["PO-A", "PO-C", "PO-B"]),
        ("status", "asc", ["PO-B", "PO-C", "PO-A"]),
        ("status", "desc", ["PO-A", "PO-C", "PO-B"]),
    ],
)
def test_sorting_all_keys_both_directions(sort_key, direction, expected_order):
    u_a = make_user("za@example.com", "Alice")
    u_b = make_user("zb@example.com", "Bob")
    base = date(2026, 6, 10)

    make_task(
        u_a,
        po_ref="PO-A",
        task_name="Alpha",
        start_date=base,
        end_date=base + timedelta(days=10),  # duration 11
        priority=Task.Priority.LOW,
        status=Task.Status.COMPLETED,
        completed_on=base + timedelta(days=1),
        assignee_user=u_a,
        assigner_user=None,
        assigner_name="Zed Manual",
    )
    make_task(
        u_b,
        po_ref="PO-B",
        task_name="Beta",
        start_date=base + timedelta(days=2),
        end_date=base + timedelta(days=3),  # duration 2
        priority=Task.Priority.HIGH,
        status=Task.Status.PENDING,
        assignee_user=None,
        assignee_name="Charlie Manual",
        assigner_user=u_b,
    )
    make_task(
        u_a,
        po_ref="PO-C",
        task_name="Gamma",
        start_date=base + timedelta(days=1),
        end_date=base + timedelta(days=5),  # duration 5
        priority=Task.Priority.NORMAL,
        status=Task.Status.PENDING,
        assignee_user=u_b,
        assigner_user=u_a,
    )

    qs = dashboard_qs(today=base)
    refs = list(apply_sort(qs, sort_key, direction).values_list("po_ref", flat=True))
    assert refs == expected_order


@pytest.mark.django_db
@pytest.mark.parametrize("sort_key,direction", [("", "desc"), ("unknown_col", "desc")])
def test_sort_unknown_and_missing_fallback_to_end_date_asc(sort_key, direction):
    u = make_user("fb@example.com", "Fallback User")
    base = date(2026, 6, 10)
    t_late = make_task(u, po_ref="LATE", start_date=base, end_date=base + timedelta(days=10))
    t_early = make_task(u, po_ref="EARLY", start_date=base, end_date=base + timedelta(days=2))

    refs = list(apply_sort(dashboard_qs(today=base), sort_key, direction).values_list("pk", flat=True))
    assert refs == [t_early.pk, t_late.pk]


@pytest.mark.django_db
def test_sort_deterministic_tie_break():
    u = make_user("tb@example.com", "Tie User")
    base = date(2026, 6, 10)
    t1 = make_task(u, po_ref="T1", start_date=base, end_date=base + timedelta(days=5))
    t2 = make_task(u, po_ref="T2", start_date=base, end_date=base + timedelta(days=5))
    t3 = make_task(u, po_ref="T3", start_date=base, end_date=base + timedelta(days=5))

    pks = list(apply_sort(dashboard_qs(today=base), "end_date", "asc").values_list("pk", flat=True))
    assert pks == [t3.pk, t2.pk, t1.pk]


@pytest.mark.django_db
def test_priority_sorting_uses_urgency_rank_not_alphabetical():
    u = make_user("prio@example.com", "Prio User")
    today = date(2026, 6, 10)
    make_task(u, po_ref="P-LOW", priority=Task.Priority.LOW, start_date=today, end_date=today)
    make_task(u, po_ref="P-NORM", priority=Task.Priority.NORMAL, start_date=today, end_date=today)
    make_task(u, po_ref="P-HIGH", priority=Task.Priority.HIGH, start_date=today, end_date=today)
    make_task(u, po_ref="P-URG", priority=Task.Priority.URGENT, start_date=today, end_date=today)

    qs = dashboard_qs(today=today)
    asc = list(apply_sort(qs, "priority", "asc").values_list("po_ref", flat=True))
    desc = list(apply_sort(qs, "priority", "desc").values_list("po_ref", flat=True))
    assert asc == ["P-URG", "P-HIGH", "P-NORM", "P-LOW"]
    assert desc == ["P-LOW", "P-NORM", "P-HIGH", "P-URG"]


@pytest.mark.django_db
def test_kpis_include_urgent_priority_and_filter():
    u = make_user("kpi-urg@example.com", "KPI Urgent")
    today = date(2026, 6, 10)
    make_task(u, po_ref="U1", priority=Task.Priority.URGENT, start_date=today, end_date=today)
    make_task(u, po_ref="H1", priority=Task.Priority.HIGH, start_date=today, end_date=today)

    res_all = task_list(dashboard_qs(today=today), u, QueryDict(""), today=today)
    assert res_all.kpis["urgent"] == 1
    assert res_all.kpis["high"] == 1

    res_urgent = task_list(dashboard_qs(today=today), u, QueryDict("priority=urgent"), today=today)
    assert list(res_urgent.queryset.values_list("po_ref", flat=True)) == ["U1"]
