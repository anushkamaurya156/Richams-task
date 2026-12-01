from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from tasks import lookups, permissions, selectors, services
from tasks.forms import TaskForm
from tasks.listing import render_task_list
from tasks.models import Task


def _safe_next_url(request):
    candidate = request.POST.get("next") or request.GET.get("next") or ""
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return reverse("tasks:dashboard")


def dashboard(request):
    """Read-only company dashboard of all tasks."""
    return render_task_list(
        request,
        base_qs=selectors.dashboard_qs(),
        page_title="Dashboard",
        show_actions=False,
        person_filters=("assignee", "assigned_by"),
        nav_key="dashboard",
    )


def my_work(request):
    """Personal tasks managed by the logged-in user."""
    return render_task_list(
        request,
        base_qs=selectors.my_work_qs(request.user),
        page_title="My Work",
        page_description="Tasks you manage yourself.",
        show_actions=True,
        person_filters=(),
        nav_key="my_work",
    )


def assigned_to_me(request):
    """Tasks assigned to the logged-in user by another registered user."""
    return render_task_list(
        request,
        base_qs=selectors.assigned_to_me_qs(request.user),
        page_title="Assigned to Me",
        page_description="Tasks delegated to you by another account holder.",
        show_actions=True,
        person_filters=("assigned_by",),
        nav_key="assigned_to_me",
    )


def assigned_by_me(request):
    """Tasks delegated by the logged-in user to others."""
    return render_task_list(
        request,
        base_qs=selectors.assigned_by_me_qs(request.user),
        page_title="Assigned by Me",
        page_description="Tasks you delegated to others.",
        show_actions=True,
        person_filters=("assignee",),
        nav_key="assigned_by_me",
        extra_context={"awaiting_count": selectors.awaiting_count(request.user)},
    )


def task_detail(request, pk):
    """Display a task's full details, allowed actions, and audit history."""
    task = get_object_or_404(
        selectors.dashboard_qs().select_related("created_by"),
        pk=pk,
    )
    task.actions = permissions.actions_for(request.user, task)
    history = selectors.task_history(task.pk)
    next_url = _safe_next_url(request)
    return render(
        request,
        "tasks/task_detail.html",
        {
            "task": task,
            "history": history,
            "next_url": next_url,
            "delete_next_url": next_url,
            "deadline_labels": selectors.DEADLINE_LABELS,
        },
    )


def add_task(request):
    """Create a new task with duplicate-name detection."""
    duplicates = []
    if request.method == "POST":
        form = TaskForm(request.POST, user=request.user)
        if form.is_valid():
            duplicates = list(
                services.find_duplicates(form.cleaned_data["task_name"])
            )
            if duplicates and request.POST.get("confirm_duplicate") != "1":
                return render(
                    request,
                    "tasks/add_task.html",
                    {
                        "form": form,
                        "duplicates": duplicates,
                        "today": timezone.localdate().isoformat(),
                        "is_edit": False,
                        "page_title": "Add Task",
                        "submit_label": "Create Task",
                        "cancel_url": reverse("tasks:dashboard"),
                    },
                )
            services.create_task(request.user, form.cleaned_data)
            messages.success(request, "Task created.")
            return redirect("tasks:dashboard")
    else:
        form = TaskForm(user=request.user)

    return render(
        request,
        "tasks/add_task.html",
        {
            "form": form,
            "duplicates": duplicates,
            "today": timezone.localdate().isoformat(),
            "is_edit": False,
            "page_title": "Add Task",
            "submit_label": "Create Task",
            "cancel_url": reverse("tasks:dashboard"),
        },
    )


def edit_task(request, pk):
    """Edit an existing task if the user has management permission."""
    task = get_object_or_404(
        Task.objects.select_related("assignee_user", "assigner_user"),
        pk=pk,
    )
    if not permissions.can_manage(request.user, task):
        raise PermissionDenied("You do not have permission to edit this task.")

    next_url = _safe_next_url(request)
    if request.method == "POST":
        form = TaskForm(request.POST, user=request.user, instance=task)
        if form.is_valid():
            _, changed = services.update_task(request.user, task.pk, form.cleaned_data)
            if changed:
                messages.success(request, "Task updated.")
            else:
                messages.info(request, "No changes to save.")
            return redirect(next_url)
    else:
        form = TaskForm(user=request.user, instance=task)

    return render(
        request,
        "tasks/add_task.html",
        {
            "form": form,
            "duplicates": [],
            "today": "",
            "is_edit": True,
            "page_title": "Edit Task",
            "submit_label": "Save Changes",
            "cancel_url": next_url,
            "next_url": next_url,
        },
    )


@require_POST
def delete_task(request, pk):
    """Permanently delete a task if permitted."""
    services.delete_task(request.user, pk)
    messages.success(request, "Task deleted.")
    return redirect(_safe_next_url(request))


@require_POST
def complete_task(request, pk):
    """Mark a task as completed directly if permitted."""
    try:
        services.complete_task_directly(request.user, pk)
    except services.StateChanged:
        messages.warning(request, "This task was already updated.")
    else:
        messages.success(request, "Task marked as completed.")
    return redirect(_safe_next_url(request))


@require_POST
def request_completion(request, pk):
    """Submit a completion request for a delegated task."""
    try:
        services.request_completion(request.user, pk, note=request.POST.get("note", ""))
    except services.StateChanged:
        messages.warning(request, "This task was already updated.")
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        messages.success(request, "Completion request sent.")
    return redirect(_safe_next_url(request))


@require_POST
def approve_task(request, pk):
    """Approve an awaiting completion request."""
    try:
        services.approve_completion(request.user, pk)
    except services.StateChanged:
        messages.warning(request, "This task was already updated.")
    else:
        messages.success(request, "Task approved and marked completed.")
    return redirect(_safe_next_url(request))


@require_POST
def reject_task(request, pk):
    """Reject an awaiting completion request with a required reason."""
    try:
        services.reject_completion(request.user, pk, reason=request.POST.get("reason", ""))
    except services.StateChanged:
        messages.warning(request, "This task was already updated.")
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        messages.success(request, "Task rejected and returned to Pending.")
    return redirect(_safe_next_url(request))


@require_GET
def lookup_po_ref(request):
    """Return latest unique PO/Ref suggestions matching optional query q."""
    values = lookups.latest_unique_values("po_ref", q=request.GET.get("q", ""))
    return JsonResponse(
        {"results": [{"value": v, "text": v} for v in values]}
    )


@require_GET
def lookup_task_name(request):
    """Return latest unique Task Name suggestions matching optional query q."""
    values = lookups.latest_unique_values("task_name", q=request.GET.get("q", ""))
    return JsonResponse(
        {"results": [{"value": v, "text": v} for v in values]}
    )
