import re
from datetime import timedelta
from pathlib import Path

import pytest
from django.conf import global_settings, settings as active_settings
from django.contrib.auth import get_user_model
from django.test import override_settings
from django.urls import URLPattern, URLResolver, get_resolver, reverse
from django.utils import timezone

from config import settings as prod_settings
from tasks.models import Task
from tasks.tests.factories import make_task, make_user

User = get_user_model()


def test_production_settings_do_not_use_md5_password_hasher():
    hashers = getattr(prod_settings, "PASSWORD_HASHERS", global_settings.PASSWORD_HASHERS)
    assert "django.contrib.auth.hashers.MD5PasswordHasher" not in hashers
    assert "django.contrib.auth.hashers.MD5PasswordHasher" in active_settings.PASSWORD_HASHERS


@pytest.mark.django_db
def test_healthz_exempt_from_ssl_redirect(client):
    with override_settings(SECURE_SSL_REDIRECT=True, SECURE_REDIRECT_EXEMPT=[r"^healthz/$"]):
        resp = client.get(reverse("core:healthz"))
    assert resp.status_code == 200
    assert resp.content == b"ok"


@pytest.mark.django_db
def test_end_to_end_lifecycle_and_deactivation(client, staff_user, other_user):
    today = timezone.localdate()

    # 1. Admin approves an email and receives a one-time invite code
    client.force_login(staff_user)
    resp = client.post(
        reverse("adminpanel:email_add"),
        {"email": "newbie@example.com"},
        follow=True,
    )
    assert resp.status_code == 200
    body = resp.content.decode()
    match = re.search(r'<code class="fs-5 user-select-all">([A-Z0-9-]+)</code>', body)
    assert match is not None
    invite_code = match.group(1)

    # 2. Person registers with invite code and logs in
    client.post(reverse("accounts:logout"))
    reg_resp = client.post(
        reverse("accounts:register"),
        {
            "email": "newbie@example.com",
            "invite_code": invite_code,
            "full_name": "Newbie User",
            "password1": "VeryStrongPass987!",
            "password2": "VeryStrongPass987!",
        },
    )
    assert reg_resp.status_code == 302
    newbie = User.objects.get(email="newbie@example.com")

    login_resp = client.post(
        reverse("accounts:login"),
        {"username": "newbie@example.com", "password": "VeryStrongPass987!"},
    )
    assert login_resp.status_code == 302

    # 3. Creator creates a task assigned to colleague (other_user) with self as Assigned By
    create_resp = client.post(
        reverse("tasks:add"),
        {
            "po_ref": "PO-E2E-1",
            "task_name": "E2E Delegated Task",
            "start_date": today.isoformat(),
            "end_date": (today + timedelta(days=2)).isoformat(),
            "details": "End to end test details",
            "followup": "",
            "priority": Task.Priority.HIGH,
            "assignee": f"user:{other_user.pk}",
            "assigned_by": "self",
        },
    )
    assert create_resp.status_code == 302
    task = Task.objects.get(po_ref="PO-E2E-1")

    # 4. Colleague logs in, acknowledges, and requests completion with a note
    client.force_login(other_user)
    ack_resp = client.post(reverse("tasks:acknowledge", args=[task.pk]))
    assert ack_resp.status_code == 302
    req_resp = client.post(
        reverse("tasks:request_completion", args=[task.pk]),
        {"note": "All done, please review"},
    )
    assert req_resp.status_code == 302

    # 5. Creator logs in and approves
    client.force_login(newbie)
    app_resp = client.post(reverse("tasks:approve", args=[task.pk]))
    assert app_resp.status_code == 302

    # 6. Dashboard, both personal views, KPIs, and Deadline Status badge reflect completion
    dash_body = client.get(reverse("tasks:dashboard")).content.decode()
    assert "E2E Delegated Task" in dash_body
    assert "On Time" in dash_body
    assert f"Completed on {today.strftime('%d %b %Y')}" in dash_body

    by_me_body = client.get(reverse("tasks:assigned_by_me")).content.decode()
    assert "E2E Delegated Task" in by_me_body
    assert "On Time" in by_me_body

    client.force_login(other_user)
    to_me_body = client.get(reverse("tasks:assigned_to_me")).content.decode()
    assert "E2E Delegated Task" in to_me_body
    assert "On Time" in to_me_body

    # 7. Admin deactivates colleague
    client.force_login(staff_user)
    deact_resp = client.post(reverse("adminpanel:user_toggle_active", args=[other_user.pk]))
    assert deact_resp.status_code == 302
    other_user.refresh_from_db()
    assert other_user.is_active is False

    # 8. Deactivated colleague cannot reach any page
    client.force_login(other_user)
    blocked_resp = client.get(reverse("tasks:dashboard"))
    assert blocked_resp.status_code == 302
    assert reverse("accounts:login") in blocked_resp.url

    # 9. Task still shows on Dashboard with colleague's name
    client.force_login(newbie)
    dash_after = client.get(reverse("tasks:dashboard")).content.decode()
    assert "E2E Delegated Task" in dash_after
    assert other_user.full_name in dash_after


@pytest.mark.django_db
def test_deactivated_user_tasks_still_render_and_people_filters_list_only_active_users(
    client, user, other_user
):
    inactive_user = make_user("inactive@example.com", "Inactive Person")
    make_task(
        user,
        po_ref="PO-INACT",
        task_name="Task For Inactive",
        assignee_user=inactive_user,
        assigner_user=user,
    )
    inactive_user.is_active = False
    inactive_user.save(update_fields=["is_active"])

    client.force_login(user)
    dash_body = client.get(reverse("tasks:dashboard")).content.decode()
    assert "Task For Inactive" in dash_body
    assert "Inactive Person" in dash_body
    assert f'<option value="{inactive_user.pk}">' not in dash_body
    assert f'<option value="{other_user.pk}">{other_user.full_name}</option>' in dash_body

    by_me_body = client.get(reverse("tasks:assigned_by_me")).content.decode()
    assert "Task For Inactive" in by_me_body
    assert f'<option value="{inactive_user.pk}">' not in by_me_body


def _iter_url_paths(urlpatterns, prefix=""):
    for entry in urlpatterns:
        if isinstance(entry, URLResolver):
            yield from _iter_url_paths(entry.url_patterns, prefix + str(entry.pattern))
        elif isinstance(entry, URLPattern):
            raw = prefix + str(entry.pattern)
            concrete = re.sub(r"<int:[^>]+>", "1", raw)
            concrete = "/" + concrete.lstrip("/")
            yield entry.name, concrete


@pytest.mark.django_db
def test_all_urls_require_login_except_public_allowlist(client):
    public_urls = {
        reverse("accounts:login"),
        reverse("accounts:register"),
        reverse("accounts:logout"),
        reverse("core:healthz"),
        reverse("core:manifest"),
        reverse("core:service_worker"),
        reverse("core:offline"),
    }
    login_url = reverse("accounts:login")

    for _, path in _iter_url_paths(get_resolver().url_patterns):
        if path in public_urls:
            continue
        resp = client.get(path)
        assert resp.status_code == 302, f"Expected 302 redirect to login for {path}, got {resp.status_code}"
        assert login_url in resp.url, f"Expected redirect to {login_url} for {path}, got {resp.url}"


def test_no_mark_safe_or_safe_filter_in_codebase():
    base_dir = Path(prod_settings.BASE_DIR)
    skip_dirs = {".venv", "venv", "migrations", "__pycache__", ".git", "staticfiles"}
    self_path = Path(__file__).resolve()

    offenders = []
    for path in base_dir.rglob("*"):
        if not path.is_file():
            continue
        if any(part in skip_dirs for part in path.parts):
            continue
        if path.resolve() == self_path:
            continue
        if path.suffix not in (".py", ".html"):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "mark_safe" in text or "|safe" in text:
            offenders.append(str(path.relative_to(base_dir)))

    assert offenders == []
