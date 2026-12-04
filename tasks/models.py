from datetime import timedelta

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone

ACTION_BODY_MAX_LENGTH = 500
ACTION_EDIT_WINDOW_MINUTES = 10
ACTION_EDIT_WINDOW = timedelta(minutes=ACTION_EDIT_WINDOW_MINUTES)


class Task(models.Model):
    """Company task with assignee/assigner tracking and completion workflow."""

    class Priority(models.TextChoices):
        URGENT = "urgent", "Urgent"
        HIGH = "high", "High"
        NORMAL = "normal", "Normal"
        LOW = "low", "Low"

        @classmethod
        def response_hints(cls) -> dict[str, str]:
            """Return response-time hint strings keyed by priority value."""
            return {
                cls.URGENT: "\u2264 8 hrs",
                cls.HIGH: "\u2264 24 hrs",
                cls.NORMAL: "\u2264 36 hrs",
                cls.LOW: "> 36 hrs",
            }

        @classmethod
        def form_choices(cls) -> list[tuple[str, str]]:
            """Return (value, label-with-hint) tuples for Add/Edit Task dropdowns."""
            hints = cls.response_hints()
            return [(value, f"{label}: {hints[value]}") for value, label in cls.choices]

        @classmethod
        def rank_order(cls) -> tuple[str, ...]:
            """Return priority values ordered from highest to lowest urgency."""
            return (cls.URGENT, cls.HIGH, cls.NORMAL, cls.LOW)

        @classmethod
        def badge_labels(cls) -> dict[str, str]:
            """Return short-name + hint badge labels keyed by priority value."""
            hints = cls.response_hints()
            return {value: f"{label} \u00b7 {hints[value]}" for value, label in cls.choices}

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        IN_PROGRESS = "in_progress", "In Progress"
        AWAITING_REVIEW = "awaiting_review", "Awaiting Review"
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
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    completion_request = models.CharField(
        max_length=10,
        choices=CompletionRequest.choices,
        default=CompletionRequest.NONE,
    )
    completion_note = models.CharField(max_length=300, blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    completion_requested_at = models.DateTimeField(null=True, blank=True)
    requested_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    completed_on = models.DateField(null=True, blank=True)
    clock_started_at = models.DateTimeField(null=True, blank=True)
    due_at = models.DateTimeField(null=True, blank=True, db_index=True)
    warn_at = models.DateTimeField(null=True, blank=True, db_index=True)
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
                    | (~Q(status="completed") & Q(completed_on__isnull=True))
                ),
                name="completed_has_date",
            ),
            models.CheckConstraint(
                condition=~Q(completion_request="awaiting") | Q(status="awaiting_review"),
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

    def deadline_info(self, now=None) -> dict[str, str]:
        """Return deadline status, label, and countdown text for single-task views."""
        from tasks.deadlines import compute_deadline_info

        return compute_deadline_info(self, now=now)

    @property
    def window_label(self) -> str:
        """Return the clock window string (e.g. '36 hrs')."""
        from tasks.deadlines import task_window_label

        return task_window_label(self)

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

    @property
    def is_self_assigned(self) -> bool:
        """Return True when the task has no distinct assigner/assignee pair."""
        if self.assignee_user_id is not None and self.assigner_user_id is not None:
            return self.assignee_user_id == self.assigner_user_id
        if self.assignee_user_id is not None and self.assigner_user_id is None:
            return False
        if self.assigner_user_id is not None and self.assignee_user_id is None:
            return False
        return True

    def recipient_for_author_id(self, author_id: int | None) -> str:
        """Derive the recipient display name for a given author, or '' for notes/system."""
        if author_id is None or self.is_self_assigned:
            return ""
        if author_id == self.assignee_user_id:
            return self.assigner_display
        if author_id == self.assigner_user_id:
            return self.assignee_display
        return ""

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


class TaskAction(models.Model):
    """Append-only chat-style action and system log entry for a Task."""

    class Kind(models.TextChoices):
        MESSAGE = "message", "Message"
        ACKNOWLEDGED = "acknowledged", "Acknowledged"
        COMPLETION_REQUESTED = "completion_requested", "Completion Requested"
        APPROVED = "approved", "Approved"
        SENT_BACK = "sent_back", "Sent Back"
        PRIORITY_CHANGED = "priority_changed", "Priority Changed"
        REASSIGNED = "reassigned", "Reassigned"
        MIGRATED = "migrated", "Migrated"

    SYSTEM_KINDS = frozenset({
        Kind.ACKNOWLEDGED,
        Kind.APPROVED,
        Kind.SENT_BACK,
        Kind.PRIORITY_CHANGED,
        Kind.REASSIGNED,
    })

    task = models.ForeignKey(
        Task,
        on_delete=models.CASCADE,
        related_name="action_logs",
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="task_actions",
    )
    kind = models.CharField(
        max_length=24,
        choices=Kind.choices,
        default=Kind.MESSAGE,
    )
    body = models.TextField(max_length=ACTION_BODY_MAX_LENGTH)
    created_at = models.DateTimeField(default=timezone.now)
    edited_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["task", "-created_at"]),
        ]
        ordering = ["created_at", "id"]

    @property
    def is_system(self) -> bool:
        """Return True for system-generated entries or entries without an author."""
        return self.author_id is None or self.kind in self.SYSTEM_KINDS

    @property
    def author_display(self) -> str:
        """Return the author's display name or 'System'."""
        if self.author is None:
            return "System"
        return self.author.full_name

    @property
    def recipient_display(self) -> str:
        """Derive the recipient name from the task's assigner/assignee pair."""
        if self.author_id is None:
            return ""
        return self.task.recipient_for_author_id(self.author_id)

    def __str__(self) -> str:
        return f"Action #{self.pk} on {self.task_id} ({self.kind})"
