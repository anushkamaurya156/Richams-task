import html as html_lib
import re
from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from tasks import selectors
from tasks.models import Task
from tasks.tests.factories import make_task, make_user


def _extract_headers(html):
    thead_match = re.search(r"<thead>(.*?)</thead>", html, re.DOTALL)
    assert thead_match is not None
    raw_headers = re.findall(r"<th\b[^>]*>(.*?)</th>", thead_match.group(1), re.DOTALL)
    cleaned = []
    for h in raw_headers:
        text = html_lib.unescape(re.sub(r"<[^>]+>", "", h))
        text = re.sub(r"[▲▼\u25b2\u25bc]", "", text)
        text = " ".join(text.split())
        cleaned.append(text)
    return cleaned


@pytest.mark.django_db
def test_anonymous_redirected_to_login(client):
    url = reverse("tasks:dashboard")
    resp = client.get(url)
    assert resp.status_code == 302
    assert resp.url == f"{reverse('accounts:login')}?next={url}"


@pytest.mark.django_db
def test_home_redirects_to_dashboard(client, user):
    client.force_login(user)
    resp = client.get(reverse("core:home"))
    assert resp.status_code == 302
    assert resp.url == reverse("tasks:dashboard")


@pytest.mark.django_db
def test_logged_in_user_sees_all_users_tasks_and_no_actions(client, user, other_user):
    t1 = make_task(user, po_ref="PO-U1", task_name="User One Task", assignee_user=user, assigner_user=user)
    t2 = make_task(other_user, po_ref="PO-U2", task_name="User Two Task", assignee_user=other_user, assigner_user=other_user)

    client.force_login(user)
    resp = client.get(reverse("tasks:dashboard"))
    assert resp.status_code == 200
    html = resp.content.decode()

    assert t1.task_name in html
    assert t2.task_name in html

    # No action buttons or forms inside the table
    table_match = re.search(r"<table\b.*?</table>", html, re.DOTALL)
    assert table_match is not None
    table_html = table_match.group(0)
    assert "<form" not in table_html
    assert "<button" not in table_html


@pytest.mark.django_db
def test_dashboard_12_headers_in_exact_order(client, user):
    make_task(user, po_ref="PO-HDR", task_name="Header Check")
    client.force_login(user)
    resp = client.get(reverse("tasks:dashboard"))
    assert resp.status_code == 200
    headers = _extract_headers(resp.content.decode())
    assert headers == [
        "PO/Ref",
        "Task Name",
        "Start Date",
        "Due",
        "Duration",
        "Details",
        "Assignee",
        "Assigned By",
        "Priority",
        "Task Status",
        "Deadline Status",
        "Latest Action / Follow-up",
    ]
    assert "Actions" not in headers


@pytest.mark.django_db
@pytest.mark.parametrize(
    "status,hours_to_due,finished_offset_hours,expected_label",
    [
        (Task.Status.IN_PROGRESS, 30, None, "On Track"),
        (Task.Status.IN_PROGRESS, 4, None, "Near Deadline"),
        (Task.Status.IN_PROGRESS, -2, None, "Delayed"),
        (Task.Status.COMPLETED, 5, -2, "On Time"),
    ],
)
def test_deadline_status_cell_and_task_status_cell_separation(
    client, user, status, hours_to_due, finished_offset_hours, expected_label
):
    from datetime import datetime
    from unittest.mock import patch
    from zoneinfo import ZoneInfo

    now = datetime(2026, 12, 4, 12, 0, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    started = now - timedelta(hours=10)
    due = now + timedelta(hours=hours_to_due)
    warn = due - timedelta(hours=9)
    completed_at = (due + timedelta(hours=finished_offset_hours)) if finished_offset_hours is not None else None
    make_task(
        user,
        po_ref="PO-DL-CELL",
        task_name="Deadline Cell Task",
        clock_started_at=started,
        due_at=due,
        warn_at=warn,
        status=status,
        completed_at=completed_at,
        completed_on=completed_at.date() if completed_at else None,
    )
    client.force_login(user)
    with patch("django.utils.timezone.now", return_value=now):
        resp = client.get(reverse("tasks:dashboard"))
    assert resp.status_code == 200
    html = resp.content.decode()

    status_cell_match = re.search(r'<td class="col-status">(.*?)</td>', html, re.DOTALL)
    deadline_cell_match = re.search(r'<td class="col-deadline[^"]*">(.*?)</td>', html, re.DOTALL)
    assert status_cell_match is not None
    assert deadline_cell_match is not None

    status_cell_html = status_cell_match.group(1)
    deadline_cell_html = deadline_cell_match.group(1)

    assert expected_label in deadline_cell_html
    for dl_label in selectors.DEADLINE_LABELS.values():
        assert dl_label not in status_cell_html


@pytest.mark.django_db
def test_empty_state_colspan(client, user):
    client.force_login(user)
    resp = client.get(reverse("tasks:dashboard"))
    assert resp.status_code == 200
    html = resp.content.decode()
    assert 'colspan="12"' in html
    assert "No tasks match the current filters." in html


@pytest.mark.django_db
def test_htmx_vs_full_page_oob_and_fragment(client, user):
    make_task(user, po_ref="PO-HTMX", task_name="HTMX Task")
    client.force_login(user)

    full_resp = client.get(reverse("tasks:dashboard"))
    full_html = full_resp.content.decode()
    assert "<html" in full_html
    assert "hx-swap-oob" not in full_html

    htmx_resp = client.get(reverse("tasks:dashboard"), HTTP_HX_REQUEST="true")
    assert htmx_resp.status_code == 200
    htmx_html = htmx_resp.content.decode()
    assert "<html" not in htmx_html
    assert "Task Progress" in htmx_html
    assert "<table" in htmx_html
    assert 'id="sort-input"' in htmx_html
    assert 'id="dir-input"' in htmx_html
    assert 'hx-swap-oob="true"' in htmx_html


@pytest.mark.django_db
def test_filters_change_table_and_kpis_matching_selectors(client, user):
    today = timezone.localdate()
    make_task(user, po_ref="H1", task_name="High Task", priority=Task.Priority.HIGH, start_date=today, end_date=today + timedelta(days=5))
    make_task(user, po_ref="L1", task_name="Low Task", priority=Task.Priority.LOW, start_date=today, end_date=today + timedelta(days=5))

    client.force_login(user)
    resp = client.get(reverse("tasks:dashboard"), {"priority": "high"})
    assert resp.status_code == 200
    html = resp.content.decode()
    assert "High Task" in html
    assert "Low Task" not in html

    expected_kpis = selectors.compute_kpis(
        selectors.apply_filters(
            selectors.dashboard_qs(),
            selectors.TaskFilters(priority="high"),
            user,
        )
    )
    assert resp.context["kpis"] == expected_kpis
    assert resp.context["kpis"]["total"] == 1
    assert resp.context["kpis"]["high"] == 1


@pytest.mark.django_db
def test_search_changes_table_but_not_kpis(client, user):
    make_task(user, po_ref="SRCH-1", task_name="Alpha Needle")
    make_task(user, po_ref="SRCH-2", task_name="Beta Haystack")

    client.force_login(user)
    resp = client.get(reverse("tasks:dashboard"), {"q": "Needle"})
    assert resp.status_code == 200
    html = resp.content.decode()
    assert "Alpha Needle" in html
    assert "Beta Haystack" not in html
    assert resp.context["kpis"]["total"] == 2


@pytest.mark.django_db
def test_pagination_30_tasks_and_invalid_pages(client, user):
    today = timezone.localdate()
    for i in range(30):
        make_task(
            user,
            po_ref=f"PG-{i:02d}",
            task_name=f"Page Task {i:02d}",
            start_date=today,
            end_date=today + timedelta(days=i + 1),
        )

    client.force_login(user)
    p1 = client.get(reverse("tasks:dashboard"))
    assert p1.status_code == 200
    assert len(p1.context["page_obj"]) == 25

    p2 = client.get(reverse("tasks:dashboard"), {"page": "2"})
    assert p2.status_code == 200
    assert len(p2.context["page_obj"]) == 5

    p999 = client.get(reverse("tasks:dashboard"), {"page": "999"})
    assert p999.status_code == 200
    assert len(p999.context["page_obj"]) == 5

    pabc = client.get(reverse("tasks:dashboard"), {"page": "abc"})
    assert pabc.status_code == 200
    assert len(pabc.context["page_obj"]) == 25


@pytest.mark.django_db
def test_sort_and_dir_and_bad_values_fallback(client, user):
    today = timezone.localdate()
    make_task(user, po_ref="PO-Z", task_name="Zebra", start_date=today, end_date=today + timedelta(days=1))
    make_task(user, po_ref="PO-A", task_name="Apple", start_date=today, end_date=today + timedelta(days=10))

    client.force_login(user)
    asc_resp = client.get(reverse("tasks:dashboard"), {"sort": "po_ref", "dir": "asc"})
    assert [t.po_ref for t in asc_resp.context["page_obj"]] == ["PO-A", "PO-Z"]

    desc_resp = client.get(reverse("tasks:dashboard"), {"sort": "po_ref", "dir": "desc"})
    assert [t.po_ref for t in desc_resp.context["page_obj"]] == ["PO-Z", "PO-A"]

    bad_resp = client.get(reverse("tasks:dashboard"), {"sort": "bogus", "dir": "sideways"})
    assert bad_resp.status_code == 200
    assert bad_resp.context["sort"] == "end_date"
    assert bad_resp.context["dir"] == "asc"
    assert [t.po_ref for t in bad_resp.context["page_obj"]] == ["PO-Z", "PO-A"]


@pytest.mark.django_db
def test_filter_panel_collapsed_and_reset_link(client, user):
    client.force_login(user)
    dashboard_url = reverse("tasks:dashboard")
    resp = client.get(dashboard_url, {"priority": "high"})
    html = resp.content.decode()

    panel_match = re.search(r'<div[^>]*id="filter-panel"[^>]*>', html)
    assert panel_match is not None
    class_match = re.search(r'class="([^"]*)"', panel_match.group(0))
    assert class_match is not None
    classes = class_match.group(1).split()
    assert "collapse" in classes
    assert "show" not in classes

    assert f'href="{dashboard_url}"' in html


@pytest.mark.django_db
def test_dashboard_constant_query_count_5_vs_30(client, user, other_user):
    today = timezone.localdate()
    client.force_login(user)

    for i in range(5):
        make_task(user, po_ref=f"QC-{i}", assignee_user=user, assigner_user=other_user, start_date=today, end_date=today + timedelta(days=2))

    with CaptureQueriesContext(connection) as ctx_5:
        r5 = client.get(reverse("tasks:dashboard"))
    assert r5.status_code == 200

    for i in range(5, 30):
        make_task(
            user,
            po_ref=f"QC-{i}",
            assignee_user=other_user if i % 2 == 0 else None,
            assignee_name="" if i % 2 == 0 else f"Manual {i}",
            assigner_user=user,
            start_date=today,
            end_date=today + timedelta(days=2),
        )

    with CaptureQueriesContext(connection) as ctx_30:
        r30 = client.get(reverse("tasks:dashboard"))
    assert r30.status_code == 200
    assert len(ctx_30) == len(ctx_5)


@pytest.mark.django_db
def test_search_input_lives_inside_filter_form_outside_results(client, user):
    client.force_login(user)
    resp = client.get(reverse("tasks:dashboard"), {"q": "Alpha"})
    assert resp.status_code == 200
    html = resp.content.decode()

    form_match = re.search(r'<form[^>]*id="filter-form"[^>]*>(.*?)</form>', html, re.DOTALL)
    assert form_match is not None
    assert 'id="search-input"' in form_match.group(1)
    assert 'value="Alpha"' in form_match.group(1)

    results_match = re.search(r'<div[^>]*id="results"[^>]*>(.*)', html, re.DOTALL)
    assert results_match is not None
    assert 'id="search-input"' not in results_match.group(1)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "url_name",
    ["tasks:dashboard", "tasks:my_work", "tasks:assigned_to_me", "tasks:assigned_by_me"],
)
def test_htmx_search_works_across_list_views_and_preserves_input(client, user, other_user, url_name):
    if url_name == "tasks:my_work":
        assignee, assigner = user, user
    elif url_name == "tasks:assigned_to_me":
        assignee, assigner = user, other_user
    elif url_name == "tasks:assigned_by_me":
        assignee, assigner = other_user, user
    else:
        assignee, assigner = user, other_user

    make_task(
        user,
        po_ref="PO-SRCH-1",
        task_name="Needle Task",
        details="Urgent Customs",
        assignee_user=assignee,
        assigner_user=assigner,
    )
    make_task(
        user,
        po_ref="PO-SRCH-2",
        task_name="Haystack Task",
        details="Routine Check",
        assignee_user=assignee,
        assigner_user=assigner,
    )

    client.force_login(user)
    resp = client.get(reverse(url_name), {"q": "needle"}, HTTP_HX_REQUEST="true")
    assert resp.status_code == 200
    html = resp.content.decode()
    assert "<html" not in html
    assert 'id="search-input"' not in html
    assert "Needle Task" in html
    assert "Haystack Task" not in html


@pytest.mark.django_db
def test_htmx_search_combines_with_filters_sort_and_empty_message(client, user):
    today = timezone.localdate()
    make_task(
        user,
        po_ref="CMB-1",
        task_name="Alpha Report",
        priority=Task.Priority.HIGH,
        start_date=today,
        end_date=today + timedelta(days=5),
    )
    make_task(
        user,
        po_ref="CMB-2",
        task_name="Alpha Summary",
        priority=Task.Priority.LOW,
        start_date=today,
        end_date=today + timedelta(days=2),
    )

    client.force_login(user)
    resp = client.get(
        reverse("tasks:dashboard"),
        {"q": "alpha", "priority": "high", "sort": "end_date", "dir": "asc"},
        HTTP_HX_REQUEST="true",
    )
    assert resp.status_code == 200
    html = resp.content.decode()
    assert "Alpha Report" in html
    assert "Alpha Summary" not in html

    empty_resp = client.get(
        reverse("tasks:dashboard"),
        {"q": "nonexistent-xyz"},
        HTTP_HX_REQUEST="true",
    )
    assert empty_resp.status_code == 200
    empty_html = empty_resp.content.decode()
    assert 'No tasks match "nonexistent-xyz".' in empty_html


@pytest.mark.django_db
def test_urgent_priority_badge_kpi_filter_and_csv(client, user):
    make_task(user, po_ref="URG-1", task_name="Urgent Task", priority=Task.Priority.URGENT)
    client.force_login(user)

    resp = client.get(reverse("tasks:dashboard"), {"priority": "urgent"})
    assert resp.status_code == 200
    html = resp.content.decode()
    assert "badge-soft-urgent" in html
    assert "kpi-card--urgent" in html
    assert '<option value="urgent" selected>Urgent</option>' in html

    csv_resp = client.get(reverse("tasks:export_csv"), {"scope": "dashboard", "priority": "urgent"})
    assert csv_resp.status_code == 200
    csv_body = b"".join(csv_resp.streaming_content).decode("utf-8-sig")
    assert "Urgent" in csv_body
    assert "URG-1" in csv_body
