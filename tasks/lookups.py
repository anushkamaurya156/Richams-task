from tasks.models import Task

ALLOWED_LOOKUP_FIELDS = ("po_ref", "task_name")


def latest_unique_values(field, q="", limit=10):
    """Return the latest unique case-insensitive values for po_ref or task_name."""
    if field not in ALLOWED_LOOKUP_FIELDS:
        raise ValueError(f"Unsupported lookup field: {field}")

    norm_field = f"{field}_norm"
    qs = Task.objects.all()
    q_clean = (q or "").strip()
    if q_clean:
        qs = qs.filter(**{f"{field}__icontains": q_clean})

    rows = list(
        qs.order_by(norm_field, "-created_at", "-id")
        .distinct(norm_field)
        .only(field, "created_at", "id")
    )
    rows.sort(key=lambda obj: (obj.created_at, obj.pk), reverse=True)
    return [getattr(obj, field) for obj in rows[:limit]]
