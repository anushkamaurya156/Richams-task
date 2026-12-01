from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.urls import reverse


class Task(models.Model):
    """Company task with assignee/assigner tracking and completion workflow."""

    class Priority(models.TextChoices):
        NORMAL = "normal", "Normal"
        HIGH = "high", "High"
        LOW = "low", "Low"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        COMPLETED = "completed", "Completed"

    class CompletionRequest(models.TextChoices):
        NONE = "none", "None"
        AWAITING = "awaiting", "Awaiting Approval"

    po_ref = models.CharField(max_length=50)
    po_ref_norm = models.CharField(max_length=50, db_index=True, editable=False)
    task_name = models.CharField(max_length=150)
    task_name_norm = models.CharField(max_length=150, db_index=True, editable=False)
    start_date = models.DateField()
    end_date = models.DateField()
    details = models.CharField(max_length=300, blank=True)
    followup = models.CharField(max_length=300, blank=True)
    priority = models.CharField(
        max_length=10,
        choices=Priority.choices,
        default=Priority.NORMAL,
    )
    assignee_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="assigned_tasks",
    )
    assignee_name = models.CharField(max_length=120, blank=True)
    assigner_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="delegated_tasks",
    )
    assigner_name = models.CharField(max_length=120, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_tasks",
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.PENDING,
    )
    completion_request = models.CharField(
        max_length=10,
        choices=CompletionRequest.choices,
        default=CompletionRequest.NONE,
    )
    completion_note = models.CharField(max_length=300, blank=True)
    requested_at = models.DateTimeField(null=True, blank=True)
    completed_on = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(end_date__gte=F("start_date")),
                name="end_after_start",
            ),
            models.CheckConstraint(
                condition=(
                    (Q(assignee_user__isnull=False) & Q(assignee_name=""))
                    | (Q(assignee_user__isnull=True) & ~Q(assignee_name=""))
                ),
                name="assignee_exactly_one",
            ),
            models.CheckConstraint(
                condition=(
                    (Q(assigner_user__isnull=False) & Q(assigner_name=""))
                    | (Q(assigner_user__isnull=True) & ~Q(assigner_name=""))
                ),
                name="assigner_exactly_one",
            ),
            models.CheckConstraint(
                condition=(
                    (Q(status="completed") & Q(completed_on__isnull=False))
                    | (Q(status="pending") & Q(completed_on__isnull=True))
                ),
                name="completed_has_date",
            ),
            models.CheckConstraint(
                condition=~Q(completion_request="awaiting") | Q(status="pending"),
                name="awaiting_only_when_pending",
            ),
        ]
        indexes = [
            models.Index(fields=["start_date", "end_date"]),
            models.Index(fields=["status", "end_date"]),
            models.Index(fields=["assignee_user", "status"]),
            models.Index(fields=["assigner_user", "status"]),
            models.Index(fields=["-created_at"]),
        ]

    def save(self, *args, **kwargs):
        self.po_ref = (self.po_ref or "").strip()
        self.task_name = (self.task_name or "").strip()
        self.details = (self.details or "").strip()
        self.followup = (self.followup or "").strip()
        self.assignee_name = (self.assignee_name or "").strip()
        self.assigner_name = (self.assigner_name or "").strip()
        self.po_ref_norm = self.po_ref.lower()
        self.task_name_norm = self.task_name.lower()
        super().save(*args, **kwargs)

    @property
    def duration_days(self):
        return (self.end_date - self.start_date).days + 1

    @property
    def assignee_display(self):
        if self.assignee_user is not None:
            return self.assignee_user.full_name
        return self.assignee_name

    @property
    def assigner_display(self):
        if self.assigner_user is not None:
            return self.assigner_user.full_name
        return self.assigner_name

    def get_absolute_url(self):
        return reverse("tasks:detail", args=[self.pk])

    def __str__(self):
        return f"{self.po_ref} - {self.task_name}"


class TaskHistory(models.Model):
    """Immutable audit log of task lifecycle events, retained after task deletion."""

    class Event(models.TextChoices):
        CREATED = "created", "Created"
        EDITED = "edited", "Edited"
        DELETED = "deleted", "Deleted"
        COMPLETION_REQUESTED = "completion_requested", "Completion Requested"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        COMPLETED = "completed", "Completed"

    task_id = models.BigIntegerField(db_index=True)
    task_label = models.CharField(max_length=220)
    event = models.CharField(max_length=25, choices=Event.choices)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    detail = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.task_label} ({self.event})"
