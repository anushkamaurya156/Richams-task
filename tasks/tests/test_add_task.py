from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from tasks.forms import TaskForm
from tasks.models import Task, TaskHistory
from tasks.tests.factories import make_task, make_user


def _valid_payload(**overrides):
    today = timezone.localdate()
    data = {
        "po_ref": "PO-2026-01",
        "task_name": "Quarterly Audit",
        "start_date": today.isoformat(),
        "end_date": (today + timedelta(days=2)).isoformat(),
        "details": "Check all invoices.",
        "assignee": "self",
        "assigned_by": "self",
        "priority": Task.Priority.NORMAL,
        "followup": "Initial review",
    }
    data.update(overrides)
    return data


@pytest.mark.django_db
class TestTaskFormAndAddView:
    def test_add_task_get_requires_login(self, client):
        resp = client.get(reverse("tasks:add"))
        assert resp.status_code == 302
        assert reverse("accounts:login") in resp.url

    def test_create_task_both_self(self, client, user):
        client.force_login(user)
        resp = client.post(reverse("tasks:add"), _valid_payload())
        assert resp.status_code == 302
        assert resp.url == reverse("tasks:dashboard")

        task = Task.objects.get()
        assert task.assignee_user == user
        assert task.assigner_user == user
        assert task.created_by == user

        history = TaskHistory.objects.get(task_id=task.pk)
        assert history.event == TaskHistory.Event.CREATED
        assert history.actor == user

    def test_create_task_manual_assignee_self_assigner(self, client, user):
        client.force_login(user)
        resp = client.post(
            reverse("tasks:add"),
            _valid_payload(assignee="manual:  External Partner  ", assigned_by="self"),
        )
        assert resp.status_code == 302
        task = Task.objects.get()
        assert task.assignee_user is None
        assert task.assignee_name == "External Partner"
        assert task.assigner_user == user

    def test_create_task_manual_assigner_self_assignee(self, client, user):
        client.force_login(user)
        resp = client.post(
            reverse("tasks:add"),
            _valid_payload(assignee="self", assigned_by="manual:Client Lead"),
        )
        assert resp.status_code == 302
        task = Task.objects.get()
        assert task.assignee_user == user
        assert task.assigner_user is None
        assert task.assigner_name == "Client Lead"

    def test_reject_both_non_self_d1(self, client, user, other_user):
        third = make_user("third@example.com", "Third User")
        client.force_login(user)
        resp = client.post(
            reverse("tasks:add"),
            _valid_payload(
                assignee=f"user:{other_user.pk}",
                assigned_by=f"user:{third.pk}",
            ),
        )
        assert resp.status_code == 200
        assert "At least one of Assignee or Assigned By must be you." in resp.content.decode()
        assert Task.objects.count() == 0

    def test_reject_manual_plus_manual(self, client, user):
        client.force_login(user)
        resp = client.post(
            reverse("tasks:add"),
            _valid_payload(
                assignee="manual:Alice",
                assigned_by="manual:Bob",
            ),
        )
        assert resp.status_code == 200
        assert "At least one of Assignee or Assigned By must be you." in resp.content.decode()
        assert Task.objects.count() == 0

    def test_end_date_is_derived_from_priority_clock(self, client, user):
        client.force_login(user)
        resp = client.post(reverse("tasks:add"), _valid_payload(priority="urgent"))
        assert resp.status_code == 302
        task = Task.objects.get(po_ref="PO-2026-01")
        assert task.due_at is not None
        assert task.warn_at is not None
        assert task.clock_started_at is not None
        assert round((task.due_at - task.clock_started_at).total_seconds() / 3600) == 8

    @pytest.mark.parametrize(
        "field,length",
        [
            ("po_ref", 51),
            ("task_name", 151),
            ("details", 301),
            ("followup", 301),
        ],
    )
    def test_reject_max_lengths(self, user, field, length):
        form = TaskForm(data=_valid_payload(**{field: "x" * length}), user=user)
        assert not form.is_valid()
        assert field in form.errors

    def test_reject_manual_name_over_120(self, user):
        form = TaskForm(
            data=_valid_payload(assignee="manual:" + ("x" * 121)),
            user=user,
        )
        assert not form.is_valid()
        assert "assignee" in form.errors

    @pytest.mark.parametrize(
        "field",
        ["po_ref", "task_name", "assignee", "assigned_by", "priority"],
    )
    def test_required_fields(self, user, field):
        payload = _valid_payload()
        payload[field] = ""
        form = TaskForm(data=payload, user=user)
        assert not form.is_valid()
        assert field in form.errors

    def test_reject_invalid_and_inactive_user_ids(self, user):
        inactive = make_user("inactive@example.com", "Inactive")
        inactive.is_active = False
        inactive.save(update_fields=["is_active"])

        for bad in ["user:abc", "user:999999", f"user:{inactive.pk}", f"user:{user.pk}", "bogus"]:
            form = TaskForm(data=_valid_payload(assignee=bad), user=user)
            assert not form.is_valid()
            assert "assignee" in form.errors

    def test_reject_invalid_priority(self, user):
        form = TaskForm(data=_valid_payload(priority="critical"), user=user)
        assert not form.is_valid()
        assert "priority" in form.errors

    def test_priority_form_choices_show_response_time_hints(self, user):
        form = TaskForm(user=user)
        assert list(form.fields["priority"].choices) == [
            ("urgent", "Urgent: \u2264 8 hrs"),
            ("high", "High: \u2264 24 hrs"),
            ("normal", "Normal: \u2264 36 hrs"),
            ("low", "Low: > 36 hrs"),
        ]
        assert form.fields["priority"].initial == Task.Priority.NORMAL

    def test_create_urgent_task_via_add_form(self, client, user):
        client.force_login(user)
        resp = client.post(reverse("tasks:add"), _valid_payload(priority="urgent"))
        assert resp.status_code == 302
        task = Task.objects.get(po_ref="PO-2026-01")
        assert task.priority == Task.Priority.URGENT

    def test_duplicate_detection_warns_and_allows_confirm(self, client, user):
        today = timezone.localdate()
        make_task(user, task_name="Prepare Report")

        client.force_login(user)
        resp = client.post(
            reverse("tasks:add"),
            _valid_payload(task_name="  prepare REPORT  "),
        )
        assert resp.status_code == 200
        body = resp.content.decode()
        assert "A task with this name already exists" in body
        assert "Prepare Report" in body
        assert Task.objects.count() == 1

        resp_confirm = client.post(
            reverse("tasks:add"),
            _valid_payload(task_name="  prepare REPORT  ", confirm_duplicate="1"),
        )
        assert resp_confirm.status_code == 302
        assert Task.objects.count() == 2

        newest = Task.objects.order_by("-id").first()
        history = TaskHistory.objects.get(task_id=newest.pk)
        assert history.event == TaskHistory.Event.CREATED
        assert history.actor == user
        assert history.detail["start_date"] == today.isoformat()

    def test_completed_task_counts_as_duplicate(self, client, user):
        today = timezone.localdate()
        make_task(
            user,
            task_name="Annual Filing",
            status=Task.Status.COMPLETED,
            completed_on=today,
        )

        client.force_login(user)
        resp = client.post(
            reverse("tasks:add"),
            _valid_payload(task_name="annual filing"),
        )
        assert resp.status_code == 200
        assert "A task with this name already exists" in resp.content.decode()
        assert Task.objects.count() == 1
