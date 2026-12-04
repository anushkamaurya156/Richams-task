from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.shortcuts import render

from tasks import permissions, selectors
from tasks.models import Task

User = get_user_model()

_VALID_SORT_KEYS = {
    "po_ref",
    "task_name",
    "start_date",
    "end_date",
    "duration",
    "assignee",
    "assigned_by",
    "priority",
    "status",
    "deadline",
}


def _validated_sort(params):
    raw_sort = (params.get("sort") or "").strip()
    raw_dir = (params.get("dir") or "").strip().lower()
    if raw_sort not in _VALID_SORT_KEYS:
        return "end_date", "asc"
    return raw_sort, ("desc" if raw_dir == "desc" else "asc")


def _count_active_filters(filters):
    defaults = selectors.TaskFilters()
    return sum(
        1
        for field_name in (
            "date_from",
            "date_to",
            "status",
            "deadline",
            "priority",
            "assignee",
            "assigned_by",
            "awaiting",
        )
        if getattr(filters, field_name) != getattr(defaults, field_name)
    )


def _build_person_options(user):
    options = [("all", "All"), ("me", "Self (me)")]
    others = (
        User.objects.filter(is_active=True)
        .exclude(pk=user.pk)
        .order_by("full_name", "id")
    )
    for other in others:
        options.append((str(other.pk), other.full_name))
    return options


def render_task_list(
    request,
    *,
    base_qs,
    page_title,
    page_description="",
    template="tasks/task_list.html",
    show_actions=False,
    person_filters=(),
    nav_key,
    extra_context=None,
):
    """Run selector pipeline, paginate, and render full task list or HTMX partial."""
    result = selectors.task_list(base_qs, request.user, request.GET)
    page_obj = Paginator(result.queryset, 25).get_page(request.GET.get("page"))
    if show_actions:
        for task in page_obj:
            task.actions = permissions.actions_for(request.user, task)
    sort, direction = _validated_sort(request.GET)

    context = {
        "page_obj": page_obj,
        "kpis": result.kpis,
        "filters": result.filters,
        "q": (request.GET.get("q") or "").strip(),
        "sort": sort,
        "dir": direction,
        "active_filter_count": _count_active_filters(result.filters),
        "person_options": _build_person_options(request.user) if person_filters else [],
        "show_actions": show_actions,
        "person_filters": tuple(person_filters),
        "page_title": page_title,
        "page_description": page_description,
        "nav_key": nav_key,
        "deadline_labels": selectors.DEADLINE_LABELS,
        "deadline_choices": [
            (key, selectors.DEADLINE_LABELS[key]) for key in selectors.DEADLINE_STATUSES
        ],
        "status_choices": Task.Status.choices,
        "priority_choices": Task.Priority.choices,
        "is_partial": bool(getattr(request, "htmx", False)),
    }
    if extra_context:
        context.update(extra_context)

    target_template = "tasks/_results.html" if context["is_partial"] else template
    return render(request, target_template, context)
