from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils import timezone

from tasks.models import Task

User = get_user_model()


def _person_to_form_value(user_obj, manual_name, current_user):
    """Map a task's user/manual person fields to a TaskForm select value."""
    if user_obj is not None:
        if current_user is not None and user_obj.pk == current_user.pk:
            return "self"
        return f"user:{user_obj.pk}"
    return f"manual:{manual_name}"


class TaskForm(forms.Form):
    """Form for creating and editing a Task with person resolution."""

    po_ref = forms.CharField(
        label="PO/Ref",
        max_length=50,
        strip=True,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "maxlength": "50",
                "autocomplete": "off",
            }
        ),
    )
    task_name = forms.CharField(
        label="Task Name",
        max_length=150,
        strip=True,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "maxlength": "150",
                "autocomplete": "off",
            }
        ),
    )
    start_date = forms.DateField(
        label="Start Date",
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )
    end_date = forms.DateField(
        label="End Date",
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )
    details = forms.CharField(
        label="Details",
        max_length=300,
        required=False,
        strip=True,
        widget=forms.Textarea(
            attrs={"rows": 3, "class": "form-control", "maxlength": "300"}
        ),
    )
    assignee = forms.CharField(
        label="Assignee",
        required=True,
        strip=True,
        initial="self",
    )
    assigned_by = forms.CharField(
        label="Assigned By",
        required=True,
        strip=True,
        initial="self",
    )
    priority = forms.ChoiceField(
        label="Priority",
        choices=Task.Priority.choices,
        initial=Task.Priority.NORMAL,
        required=True,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    followup = forms.CharField(
        label="Latest Action / Follow-up",
        max_length=300,
        required=False,
        strip=True,
        widget=forms.Textarea(
            attrs={"rows": 3, "class": "form-control", "maxlength": "300"}
        ),
    )

    def __init__(self, data=None, user=None, instance=None, *args, **kwargs):
        self.user = user
        self.instance = instance
        if instance is not None:
            initial = kwargs.setdefault("initial", {})
            initial.setdefault("po_ref", instance.po_ref)
            initial.setdefault("task_name", instance.task_name)
            initial.setdefault("start_date", instance.start_date)
            initial.setdefault("end_date", instance.end_date)
            initial.setdefault("details", instance.details)
            initial.setdefault("priority", instance.priority)
            initial.setdefault("followup", instance.followup)
            initial.setdefault(
                "assignee",
                _person_to_form_value(
                    instance.assignee_user, instance.assignee_name, user
                ),
            )
            initial.setdefault(
                "assigned_by",
                _person_to_form_value(
                    instance.assigner_user, instance.assigner_name, user
                ),
            )
        super().__init__(data=data, *args, **kwargs)
        self._resolved_people = {}

    def _existing_person_user(self, field_name):
        if self.instance is None:
            return None
        if field_name == "assignee":
            return self.instance.assignee_user
        if field_name == "assigned_by":
            return self.instance.assigner_user
        return None

    def _resolve_person(self, value, field_name):
        """Resolve 'self', 'user:<id>', or 'manual:<name>' to (user_obj, name)."""
        raw = (value or "").strip()
        if raw == "self":
            if self.user is None:
                raise ValidationError("Current user is required.")
            return self.user, ""

        if raw.startswith("user:"):
            id_part = raw[5:]
            if not id_part.isdigit():
                raise ValidationError("Select a valid user.")
            user_id = int(id_part)
            if self.user is not None and user_id == self.user.pk:
                raise ValidationError("Use 'Self' to select yourself.")

            existing_user = self._existing_person_user(field_name)
            if existing_user is not None and existing_user.pk == user_id:
                return existing_user, ""

            target = User.objects.filter(pk=user_id, is_active=True).first()
            if target is None:
                raise ValidationError("Selected user is not active or does not exist.")
            return target, ""

        if raw.startswith("manual:"):
            name = raw[7:].strip()
            if not name:
                raise ValidationError("Manual name cannot be blank.")
            if len(name) > 120:
                raise ValidationError("Manual name must be 120 characters or fewer.")
            return None, name

        raise ValidationError("Invalid person selection.")

    def clean_assignee(self):
        value = self.cleaned_data.get("assignee", "")
        self._resolved_people["assignee"] = self._resolve_person(value, "assignee")
        return value

    def clean_assigned_by(self):
        value = self.cleaned_data.get("assigned_by", "")
        self._resolved_people["assigned_by"] = self._resolve_person(
            value, "assigned_by"
        )
        return value

    def clean(self):
        cleaned_data = super().clean()

        assignee_pair = self._resolved_people.get("assignee")
        assigner_pair = self._resolved_people.get("assigned_by")

        if assignee_pair is not None:
            cleaned_data["assignee_user"], cleaned_data["assignee_name"] = assignee_pair
        if assigner_pair is not None:
            cleaned_data["assigner_user"], cleaned_data["assigner_name"] = assigner_pair

        if assignee_pair is not None and assigner_pair is not None:
            is_self_assignee = assignee_pair[0] == self.user
            is_self_assigner = assigner_pair[0] == self.user
            if not (is_self_assignee or is_self_assigner):
                raise ValidationError(
                    "At least one of Assignee or Assigned By must be you."
                )

        start_date = cleaned_data.get("start_date")
        end_date = cleaned_data.get("end_date")
        if start_date and end_date and end_date < start_date:
            self.add_error(
                "end_date", "End date must be on or after the start date."
            )

        if end_date:
            if self.instance is None or end_date != self.instance.end_date:
                today = timezone.localdate()
                if end_date < today:
                    self.add_error("end_date", "End date must be today or later.")

        return cleaned_data

    def get_people_options(self, field_name):
        """Return select options for assignee/assigned_by preserving manual and inactive instance values."""
        if self.is_bound:
            current_value = (self.data.get(field_name) or "").strip()
        else:
            current_value = self.initial.get(field_name, "self")

        options = [
            {
                "value": "self",
                "label": "Self (me)",
                "selected": current_value == "self",
            }
        ]

        other_users = User.objects.filter(is_active=True)
        if self.user is not None:
            other_users = other_users.exclude(pk=self.user.pk)
        other_users = other_users.order_by("full_name", "email")

        seen_user_ids = set()
        for u in other_users:
            seen_user_ids.add(u.pk)
            opt_value = f"user:{u.pk}"
            options.append(
                {
                    "value": opt_value,
                    "label": u.full_name,
                    "selected": current_value == opt_value,
                }
            )

        existing_user = self._existing_person_user(field_name)
        if (
            existing_user is not None
            and (self.user is None or existing_user.pk != self.user.pk)
            and existing_user.pk not in seen_user_ids
        ):
            opt_value = f"user:{existing_user.pk}"
            options.append(
                {
                    "value": opt_value,
                    "label": f"{existing_user.full_name} (inactive)",
                    "selected": current_value == opt_value,
                }
            )

        if current_value.startswith("manual:"):
            manual_label = current_value[7:].strip()
            if manual_label:
                options.append(
                    {
                        "value": f"manual:{manual_label}",
                        "label": manual_label,
                        "selected": True,
                    }
                )

        return options

    def assignee_options(self):
        return self.get_people_options("assignee")

    def assigned_by_options(self):
        return self.get_people_options("assigned_by")
