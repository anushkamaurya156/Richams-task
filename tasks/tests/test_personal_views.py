import html as html_lib
import re

import pytest
from django.urls import reverse

from tasks.models import Task
from tasks.permissions import actions_for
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
@pytest.mark.parametrize(
    "url_name,args_fn",
    [
        ("tasks:my_work", lambda t: []),
        ("tasks:assigned_to_me", lambda t: []),
        ("tasks:assigned_by_me", lambda t: []),
        ("tasks:edit", lambda t: [t.pk]),
        ("tasks:delete", lambda t: [t.pk]),
        ("tasks:complete", lambda t: [t.pk]),
    ],
)
def test_anonymous_redirected_to_login(client, user, url_name, args_fn):
    task = make_task(user)
    url = reverse(url_name, args=args_fn(task))
    resp = client.get(url) if url_name != "tasks:delete" and url_name != "tasks:complete" else client.post(url)
    assert resp.status_code == 302
    assert resp.url.startswith(reverse("accounts:login"))


@pytest.mark.django_db
def test_personal_views_task_membership_and_kpis(client, user, other_user):
    t_self = make_task(user, po_ref="MW-1", task_name="My Self Task", assignee_user=user, assigner_user=user)
    t_manual_boss = make_task(user, po_ref="MW-2", task_name="My Manual Boss Task", assignee_user=user, assigner_user=None, assigner_name="External Boss")
    t_to_me = make_task(other_user, po_ref="ATM-1", task_name="Delegated To Me", assignee_user=user, assigner_user=other_user)
    t_by_me_reg = make_task(user, po_ref="ABM-1", task_name="Delegated Reg", assignee_user=other_user, assigner_user=user)
    t_by_me_man = make_task(user, po_ref="ABM-2", task_name="Delegated Manual", assignee_user=None, assignee_name="Ext Worker", assigner_user=user)
    t_other = make_task(other_user, po_ref="OTH-1", task_name="Unrelated Other", assignee_user=other_user, assigner_user=other_user)

    client.force_login(user)

    r_mw = client.get(reverse("tasks:my_work"))
    assert r_mw.status_code == 200
    assert set(t.pk for t in r_mw.context["page_obj"]) == {t_self.pk, t_manual_boss.pk}
    assert r_mw.context["kpis"]["total"] == 2

    r_atm = client.get(reverse("tasks:assigned_to_me"))
    assert r_atm.status_code == 200
    assert set(t.pk for t in r_atm.context["page_obj"]) == {t_to_me.pk}
    assert r_atm.context["kpis"]["total"] == 1

    r_abm = client.get(reverse("tasks:assigned_by_me"))
    assert r_abm.status_code == 200
    assert set(t.pk for t in r_abm.context["page_obj"]) == {t_by_me_reg.pk, t_by_me_man.pk}
    assert r_abm.context["kpis"]["total"] == 2
    assert t_other.task_name not in r_abm.content.decode()


@pytest.mark.django_db
def test_personal_views_filter_controls(client, user):
    client.force_login(user)

    mw_html = client.get(reverse("tasks:my_work")).content.decode()
    assert 'id="id_assignee"' not in mw_html
    assert 'id="id_assigned_by"' not in mw_html

    atm_html = client.get(reverse("tasks:assigned_to_me")).content.decode()
    assert 'id="id_assignee"' not in atm_html
    assert 'id="id_assigned_by"' in atm_html

    abm_html = client.get(reverse("tasks:assigned_by_me")).content.decode()
    assert 'id="id_assignee"' in abm_html
    assert 'id="id_assigned_by"' not in abm_html


@pytest.mark.django_db
@pytest.mark.parametrize(
    "url_name",
    ["tasks:my_work", "tasks:assigned_to_me", "tasks:assigned_by_me"],
)
def test_personal_views_headers_and_empty_colspan(client, user, url_name):
    client.force_login(user)
    resp = client.get(reverse(url_name))
    assert resp.status_code == 200
    html = resp.content.decode()
    assert _extract_headers(html) == [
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
        "Actions",
    ]
    assert 'colspan="13"' in html


@pytest.mark.django_db
def test_action_buttons_match_permission_matrix(client, user, other_user):
    make_task(user, po_ref="MW-ACT", assignee_user=user, assigner_user=user)
    make_task(other_user, po_ref="ATM-ACT", assignee_user=user, assigner_user=other_user)
    t_reg = make_task(user, po_ref="ABM-REG", assignee_user=other_user, assigner_user=user)
    t_man = make_task(user, po_ref="ABM-MAN", assignee_user=None, assignee_name="Ext", assigner_user=user)

    client.force_login(user)

    # My Work: Edit, Delete, Complete
    mw_html = client.get(reverse("tasks:my_work")).content.decode()
    assert ">Edit</a>" in mw_html
    assert ">Complete</button>" in mw_html
    assert ">Delete</button>" in mw_html

    # Assigned to Me: none of Edit, Delete, Complete
    atm_html = client.get(reverse("tasks:assigned_to_me")).content.decode()
    assert ">Edit</a>" not in atm_html
    assert ">Complete</button>" not in atm_html
    assert ">Delete</button>" not in atm_html

    # Assigned by Me: registered assignee -> Edit & Delete only; manual assignee -> Edit, Delete & Complete
    abm_html = client.get(reverse("tasks:assigned_by_me")).content.decode()
    assert reverse("tasks:edit", args=[t_reg.pk]) in abm_html
    assert reverse("tasks:delete", args=[t_reg.pk]) in abm_html
    assert reverse("tasks:complete", args=[t_reg.pk]) not in abm_html
    assert reverse("tasks:edit", args=[t_man.pk]) in abm_html
    assert reverse("tasks:delete", args=[t_man.pk]) in abm_html
    assert reverse("tasks:complete", args=[t_man.pk]) in abm_html

    # Dashboard: still no Actions
    dash_html = client.get(reverse("tasks:dashboard")).content.decode()
    assert ">Edit</a>" not in dash_html
    assert ">Complete</button>" not in dash_html
    assert ">Delete</button>" not in dash_html


@pytest.mark.django_db
def test_actions_for_helper():
    u1 = make_user("af1@example.com", "AF One")
    u2 = make_user("af2@example.com", "AF Two")

    t_self = make_task(u1, assignee_user=u1, assigner_user=u1)
    assert actions_for(u1, t_self) == {
        "edit": True,
        "delete": True,
        "acknowledge": False,
        "complete": True,
        "request": False,
        "approve": False,
        "reject": False,
    }

    t_delegated = make_task(u2, assignee_user=u1, assigner_user=u2)
    assert actions_for(u1, t_delegated) == {
        "edit": False,
        "delete": False,
        "acknowledge": True,
        "complete": False,
        "request": False,
        "approve": False,
        "reject": False,
    }
    assert actions_for(u2, t_delegated) == {
        "edit": True,
        "delete": True,
        "acknowledge": False,
        "complete": False,
        "request": False,
        "approve": False,
        "reject": False,
    }
