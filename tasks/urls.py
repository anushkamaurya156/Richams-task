from django.urls import path

from tasks import views

app_name = "tasks"

urlpatterns = [
    path("dashboard/", views.dashboard, name="dashboard"),
    path("me/work/", views.my_work, name="my_work"),
    path("me/assigned-to-me/", views.assigned_to_me, name="assigned_to_me"),
    path("me/assigned-by-me/", views.assigned_by_me, name="assigned_by_me"),
    path("tasks/new/", views.add_task, name="add"),
    path("tasks/export/csv/", views.export_tasks_csv, name="export_csv"),
    path("tasks/<int:pk>/", views.task_detail, name="detail"),
    path("tasks/<int:pk>/edit/", views.edit_task, name="edit"),
    path("tasks/<int:pk>/delete/", views.delete_task, name="delete"),
    path("tasks/<int:pk>/complete/", views.complete_task, name="complete"),
    path("tasks/<int:pk>/acknowledge/", views.acknowledge_task, name="acknowledge"),
    path("tasks/<int:pk>/request-completion/", views.request_completion, name="request_completion"),
    path("tasks/<int:pk>/approve/", views.approve_task, name="approve"),
    path("tasks/<int:pk>/reject/", views.reject_task, name="reject"),
    path("tasks/<int:pk>/actions/", views.task_actions_modal, name="action_log"),
    path("tasks/actions/<int:action_id>/edit/", views.edit_task_action_view, name="edit_action"),
    path("api/lookups/po-ref/", views.lookup_po_ref, name="lookup_po_ref"),
    path("api/lookups/task-names/", views.lookup_task_name, name="lookup_task_name"),
]
