from django.urls import path

from tasks import views

app_name = "tasks"

urlpatterns = [
    path("dashboard/", views.dashboard, name="dashboard"),
    path("tasks/new/", views.add_task, name="add"),
    path("api/lookups/po-ref/", views.lookup_po_ref, name="lookup_po_ref"),
    path("api/lookups/task-names/", views.lookup_task_name, name="lookup_task_name"),
]
