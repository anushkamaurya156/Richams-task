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
        "End Date",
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
    "status,end_offset,completed_offset,expected_label",
    [
        (Task.Status.PENDING, 10, None, "Upcoming"),
        (Task.Status.PENDING, 2, None, "Near Deadline"),
        (Task.Status.PENDING, -2, None, "Delayed"),
        (Task.Status.COMPLETED, 0, 0, "On Time"),
    ],
)
def test_deadline_status_cell_and_task_status_cell_separation(
    client, user, status, end_offset, completed_offset, expected_label
):
    today = timezone.localdate()
    make_task(
        user,
        po_ref="PO-DL-CELL",
        task_name="Deadline Cell Task",
        start_date=today - timedelta(days=5),
        end_date=today + timedelta(days=end_offset),
        status=status,
        completed_on=(today + timedelta(days=completed_offset)) if completed_offset is not None else None,
    )
    client.force_login(user)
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
