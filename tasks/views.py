from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET

from tasks import lookups, services
from tasks.forms import TaskForm
from tasks.models import Task


def dashboard(request):
    """Temporary dashboard placeholder until Part 5."""
    return render(
        request,
        "tasks/dashboard_placeholder.html",
        {"total_tasks": Task.objects.count()},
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
        },
    )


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
