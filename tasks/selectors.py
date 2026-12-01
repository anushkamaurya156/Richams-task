from dataclasses import dataclass
from datetime import date, datetime, timedelta

from django.db.models import (
    Case,
    CharField,
    Count,
    DurationField,
    ExpressionWrapper,
    F,
    IntegerField,
    JSONField,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Value,
    When,
)
from django.db.models.functions import Coalesce, Lower
from django.utils import timezone

from tasks.models import Task, TaskHistory

DEADLINE_STATUSES = ("upcoming", "near", "delayed", "on_time")

DEADLINE_LABELS = {
    "upcoming": "Upcoming",
    "near": "Near Deadline",
    "delayed": "Delayed",
    "on_time": "On Time",
}

_VALID_STATUSES = {"all", Task.Status.PENDING, Task.Status.COMPLETED}
_VALID_DEADLINES = {"all", *DEADLINE_STATUSES}
_VALID_PRIORITIES = {"all", Task.Priority.NORMAL, Task.Priority.HIGH, Task.Priority.LOW}

_SORT_FIELDS = {
    "po_ref": ("po_ref",),
    "task_name": ("task_name",),
    "start_date": ("start_date",),
    "end_date": ("end_date",),
    "duration": ("span",),
    "assignee": ("assignee_sort_name",),
    "assigned_by": ("assigner_sort_name",),
    "priority": ("priority_rank",),
    "status": ("status_rank", "end_date"),
}


@dataclass(frozen=True)
class TaskFilters:
    date_from: date | None = None
    date_to: date | None = None
    status: str = "all"
    deadline: str = "all"
    priority: str = "all"
    assignee: str = "all"
    assigned_by: str = "all"
    awaiting: bool = False


@dataclass(frozen=True)
class TaskListResult:
    filters: TaskFilters
    filtered: QuerySet
    queryset: QuerySet
    kpis: dict[str, int]


def annotate_task_fields(qs, today=None):
    """Annotate computed deadline_status, sort helpers, ranks, and duration span."""
    ref_date = today or timezone.localdate()
    near_cutoff = ref_date + timedelta(days=3)

    deadline_case = Case(
        When(
            status=Task.Status.COMPLETED,
            completed_on__lte=F("end_date"),
            then=Value("on_time"),
        ),
        When(
            status=Task.Status.COMPLETED,
            completed_on__gt=F("end_date"),
            then=Value("delayed"),
        ),
        When(
            status=Task.Status.PENDING,
            end_date__lt=ref_date,
            then=Value("delayed"),
        ),
        When(
            status=Task.Status.PENDING,
            end_date__lte=near_cutoff,
            then=Value("near"),
        ),
        default=Value("upcoming"),
        output_field=CharField(),
    )

    priority_case = Case(
        When(priority=Task.Priority.HIGH, then=Value(1)),
        When(priority=Task.Priority.NORMAL, then=Value(2)),
        When(priority=Task.Priority.LOW, then=Value(3)),
        default=Value(2),
        output_field=IntegerField(),
    )

    status_case = Case(
        When(status=Task.Status.PENDING, then=Value(0)),
        When(status=Task.Status.COMPLETED, then=Value(1)),
        default=Value(0),
        output_field=IntegerField(),
    )

    latest_workflow_qs = TaskHistory.objects.filter(
        task_id=OuterRef("pk"),
        event__in=[
            TaskHistory.Event.COMPLETION_REQUESTED,
            TaskHistory.Event.APPROVED,
            TaskHistory.Event.REJECTED,
            TaskHistory.Event.COMPLETED,
        ],
    ).order_by("-created_at", "-id")

    return qs.annotate(
        deadline_status=deadline_case,
        assignee_sort_name=Lower(Coalesce("assignee_user__full_name", "assignee_name")),
        assigner_sort_name=Lower(Coalesce("assigner_user__full_name", "assigner_name")),
        priority_rank=priority_case,
        status_rank=status_case,
        span=ExpressionWrapper(
            F("end_date") - F("start_date"),
            output_field=DurationField(),
        ),
        latest_workflow_event=Subquery(
            latest_workflow_qs.values("event")[:1],
            output_field=CharField(),
        ),
        latest_workflow_detail=Subquery(
            latest_workflow_qs.values("detail")[:1],
            output_field=JSONField(),
        ),
    )


def _base_qs(today=None):
    return annotate_task_fields(
        Task.objects.select_related("assignee_user", "assigner_user"),
        today=today,
    )


def dashboard_qs(today=None):
    """Return all tasks for the read-only company dashboard."""
    return _base_qs(today=today)


def my_work_qs(user, today=None):
    """Return tasks assigned to user by self or a manual assigner."""
    return _base_qs(today=today).filter(
        Q(assignee_user=user) & (Q(assigner_user=user) | Q(assigner_user__isnull=True))
    )


def assigned_to_me_qs(user, today=None):
    """Return tasks assigned to user by another registered user."""
    return _base_qs(today=today).filter(
        Q(assignee_user=user) & Q(assigner_user__isnull=False) & ~Q(assigner_user=user)
    )


def assigned_by_me_qs(user, today=None):
    """Return tasks assigned by user to another registered user or a manual assignee."""
    return _base_qs(today=today).filter(
        Q(assigner_user=user) & (Q(assignee_user__isnull=True) | ~Q(assignee_user=user))
    )


def awaiting_count(user):
    """Return the number of tasks assigned by user with an awaiting completion request."""
    return assigned_by_me_qs(user).filter(
        completion_request=Task.CompletionRequest.AWAITING
    ).count()


def _parse_date(raw):
    if not raw or not isinstance(raw, str):
        return None
    try:
        return datetime.strptime(raw.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def _parse_choice(raw, valid_set, default="all"):
    if not isinstance(raw, str):
        return default
    val = raw.strip()
    return val if val in valid_set else default


def _parse_person(raw):
    if not isinstance(raw, str):
        return "all"
    val = raw.strip()
    if val in ("all", "me"):
        return val
    if val.isdigit() and int(val) > 0:
        return str(int(val))
    return "all"


def _parse_bool(raw):
    if not isinstance(raw, str):
        return False
    return raw.strip().lower() in ("1", "true", "yes", "on")


def parse_filters(querydict):
    """Parse filter parameters from a QueryDict, falling back safely on invalid values."""
    params = querydict or {}
    return TaskFilters(
        date_from=_parse_date(params.get("date_from")),
        date_to=_parse_date(params.get("date_to")),
        status=_parse_choice(params.get("status"), _VALID_STATUSES),
        deadline=_parse_choice(params.get("deadline"), _VALID_DEADLINES),
        priority=_parse_choice(params.get("priority"), _VALID_PRIORITIES),
        assignee=_parse_person(params.get("assignee")),
        assigned_by=_parse_person(params.get("assigned_by")),
        awaiting=_parse_bool(params.get("awaiting")),
    )


def apply_filters(qs, filters, user):
    """Apply TaskFilters to qs using AND semantics."""
    if filters.date_from and filters.date_to and filters.date_from > filters.date_to:
        return qs.none()

    if filters.date_from is not None:
        qs = qs.filter(end_date__gte=filters.date_from)
    if filters.date_to is not None:
        qs = qs.filter(start_date__lte=filters.date_to)
    if filters.status != "all":
        qs = qs.filter(status=filters.status)
    if filters.deadline != "all":
        qs = qs.filter(deadline_status=filters.deadline)
    if filters.priority != "all":
        qs = qs.filter(priority=filters.priority)

    if filters.assignee == "me":
        qs = qs.filter(assignee_user=user)
    elif filters.assignee != "all":
        qs = qs.filter(assignee_user_id=int(filters.assignee))

    if filters.assigned_by == "me":
        qs = qs.filter(assigner_user=user)
    elif filters.assigned_by != "all":
        qs = qs.filter(assigner_user_id=int(filters.assigned_by))

    if filters.awaiting:
        qs = qs.filter(completion_request=Task.CompletionRequest.AWAITING)

    return qs


def apply_search(qs, q):
    """Filter qs so every whitespace-separated token matches at least one text field."""
    tokens = (q or "").strip().split()
    for token in tokens:
        qs = qs.filter(
            Q(po_ref__icontains=token)
            | Q(task_name__icontains=token)
            | Q(details__icontains=token)
            | Q(followup__icontains=token)
            | Q(assignee_name__icontains=token)
            | Q(assigner_name__icontains=token)
            | Q(assignee_user__full_name__icontains=token)
            | Q(assigner_user__full_name__icontains=token)
        )
    return qs


def apply_sort(qs, sort, direction):
    """Sort qs by a whitelisted key and direction, with deterministic tie-breakers."""
    sort_key = (sort or "").strip() if isinstance(sort, str) else ""
    if sort_key not in _SORT_FIELDS:
        fields = ("end_date",)
        desc = False
    else:
        fields = _SORT_FIELDS[sort_key]
        desc = (direction or "").strip().lower() == "desc"

    order_args = [f"-{f}" if desc else f for f in fields]
    order_args.extend(["-created_at", "-id"])
    return qs.order_by(*order_args)


def compute_kpis(qs):
    """Compute all dashboard/view KPIs in a single aggregate query."""
    data = qs.order_by().aggregate(
        total=Count("id"),
        pending=Count("id", filter=Q(status=Task.Status.PENDING)),
        completed=Count("id", filter=Q(status=Task.Status.COMPLETED)),
        upcoming=Count("id", filter=Q(deadline_status="upcoming")),
        near=Count("id", filter=Q(deadline_status="near")),
        delayed=Count("id", filter=Q(deadline_status="delayed")),
        on_time=Count("id", filter=Q(deadline_status="on_time")),
        high=Count("id", filter=Q(priority=Task.Priority.HIGH)),
        normal=Count("id", filter=Q(priority=Task.Priority.NORMAL)),
        low=Count("id", filter=Q(priority=Task.Priority.LOW)),
    )
    return {key: int(val or 0) for key, val in data.items()}


def task_list(base_qs, user, params, today=None):
    """Apply filters, KPI aggregation, search, and sort for a task list view."""
    qs = annotate_task_fields(base_qs, today=today) if today is not None else base_qs
    filters = parse_filters(params)
    filtered = apply_filters(qs, filters, user)
    kpis = compute_kpis(filtered)
    searched = apply_search(filtered, params.get("q", "") if params else "")
    sorted_qs = apply_sort(
        searched,
        params.get("sort", "") if params else "",
        params.get("dir", "") if params else "",
    )
    return TaskListResult(
        filters=filters,
        filtered=filtered,
        queryset=sorted_qs,
        kpis=kpis,
    )


def task_history(task_id):
    """Return the latest 100 TaskHistory rows for a task, newest first."""
    return (
        TaskHistory.objects.filter(task_id=task_id)
        .select_related("actor")
        .order_by("-created_at", "-id")[:100]
    )
