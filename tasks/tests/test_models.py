from datetime import timedelta

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from tasks.models import Task
from tasks.tests.factories import make_task, make_user


@pytest.mark.django_db
class TestTaskModel:
    def test_save_strips_whitespace_and_sets_norm_fields(self):
        user = make_user("a@example.com", "Alice")
        today = timezone.localdate()
        task = Task.objects.create(
            po_ref="  PO-123  ",
            task_name="  Prepare REPORT  ",
            start_date=today,
            end_date=today + timedelta(days=1),
            details="  Some details  ",
            followup="  Follow up  ",
            assignee_user=None,
            assignee_name="  External Vendor  ",
            assigner_user=user,
            created_by=user,
        )
        assert task.po_ref == "PO-123"
        assert task.po_ref_norm == "po-123"
        assert task.task_name == "Prepare REPORT"
        assert task.task_name_norm == "prepare report"
        assert task.details == "Some details"
        assert task.followup == "Follow up"
        assert task.assignee_name == "External Vendor"
        assert task.assignee_display == "External Vendor"
        assert task.assigner_display == "Alice"

    def test_duration_days(self):
        user = make_user("a@example.com", "Alice")
        today = timezone.localdate()
        one_day = make_task(user, start_date=today, end_date=today)
        three_days = make_task(
            user, start_date=today, end_date=today + timedelta(days=2)
        )
        assert one_day.duration_days == 1
        assert three_days.duration_days == 3

    def test_constraint_end_after_start(self):
        user = make_user("a@example.com", "Alice")
        today = timezone.localdate()
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                make_task(
                    user,
                    start_date=today,
                    end_date=today - timedelta(days=1),
                )

    def test_constraint_assignee_exactly_one(self):
        user = make_user("a@example.com", "Alice")
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                make_task(user, assignee_user=user, assignee_name="Manual")

        with pytest.raises(IntegrityError):
            with transaction.atomic():
                make_task(user, assignee_user=None, assignee_name="")

    def test_constraint_assigner_exactly_one(self):
        user = make_user("a@example.com", "Alice")
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                make_task(user, assigner_user=user, assigner_name="Manual")

        with pytest.raises(IntegrityError):
            with transaction.atomic():
                make_task(user, assigner_user=None, assigner_name="")

    def test_constraint_completed_has_date(self):
        user = make_user("a@example.com", "Alice")
        today = timezone.localdate()
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                make_task(user, status=Task.Status.COMPLETED, completed_on=None)

        with pytest.raises(IntegrityError):
            with transaction.atomic():
                make_task(user, status=Task.Status.PENDING, completed_on=today)

    def test_constraint_awaiting_only_when_pending(self):
        user = make_user("a@example.com", "Alice")
        today = timezone.localdate()
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                make_task(
                    user,
                    status=Task.Status.COMPLETED,
                    completed_on=today,
                    completion_request=Task.CompletionRequest.AWAITING,
                )
