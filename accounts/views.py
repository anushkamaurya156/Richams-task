from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.password_validation import password_validators_help_texts
from django.contrib.auth.views import PasswordChangeView
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views.decorators.http import require_POST
from django_ratelimit.decorators import ratelimit

from accounts import services
from accounts.decorators import staff_required
from accounts.forms import (
    ApprovedEmailForm,
    RegisterForm,
    StyledPasswordChangeForm,
)
from accounts.models import ApprovedEmail

User = get_user_model()


@login_not_required
@ratelimit(key="ip", rate="10/h", method="POST", block=True)
def register(request):
    """Register a new user using a pre-approved email and one-time invite code."""
    if request.user.is_authenticated:
        return redirect("core:home")

    if request.method == "POST":
        form = RegisterForm(request.POST)
        if form.is_valid():
            try:
                services.register_user(
                    email=form.cleaned_data["email"],
                    invite_code=form.cleaned_data["invite_code"],
                    full_name=form.cleaned_data["full_name"],
                    password=form.cleaned_data["password1"],
                )
            except ValidationError as exc:
                for msg in exc.messages:
                    form.add_error(None, msg)
            else:
                messages.success(request, "Registration complete. Please log in.")
                return redirect("accounts:login")
    else:
        form = RegisterForm()

    return render(request, "accounts/register.html", {"form": form})


class CustomPasswordChangeView(PasswordChangeView):
    """Password change view that clears must_change_password on success."""

    template_name = "accounts/password_change.html"
    form_class = StyledPasswordChangeForm
    success_url = reverse_lazy("core:home")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["password_rules"] = password_validators_help_texts()
        return context

    def form_valid(self, form):
        response = super().form_valid(form)
        if self.request.user.must_change_password:
            self.request.user.must_change_password = False
            self.request.user.save(update_fields=["must_change_password"])
        messages.success(self.request, "Your password has been changed.")
        return response


@staff_required
def admin_index(request):
    """Redirect admin-panel root to the approved emails page."""
    return redirect("adminpanel:emails")


@staff_required
def admin_emails(request):
    """List approved emails and display the add-email form."""
    secret_flash = request.session.pop("secret_flash", None)
    emails = ApprovedEmail.objects.select_related("user", "added_by").order_by(
        "-added_at"
    )
    form = ApprovedEmailForm()
    return render(
        request,
        "adminpanel/emails.html",
        {
            "emails": emails,
            "form": form,
            "secret_flash": secret_flash,
        },
    )


@staff_required
@require_POST
def admin_email_add(request):
    """Approve a new email address and flash its one-time invite code."""
    form = ApprovedEmailForm(request.POST)
    if form.is_valid():
        try:
            approved, plain_code = services.add_approved_email(
                email=form.cleaned_data["email"],
                added_by=request.user,
            )
        except ValidationError as exc:
            for msg in exc.messages:
                form.add_error("email", msg)
        else:
            request.session["secret_flash"] = {
                "title": f"Invite code for {approved.email}",
                "secret": plain_code,
            }
            return redirect("adminpanel:emails")

    emails = ApprovedEmail.objects.select_related("user", "added_by").order_by(
        "-added_at"
    )
    return render(
        request,
        "adminpanel/emails.html",
        {
            "emails": emails,
            "form": form,
            "secret_flash": None,
        },
    )


@staff_required
@require_POST
def admin_email_regenerate(request, pk):
    """Regenerate the invite code for a pending approved email."""
    approved = get_object_or_404(ApprovedEmail, pk=pk)
    try:
        plain_code = services.regenerate_invite_code(approved)
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        request.session["secret_flash"] = {
            "title": f"New invite code for {approved.email}",
            "secret": plain_code,
        }
    return redirect("adminpanel:emails")


@staff_required
@require_POST
def admin_email_delete(request, pk):
    """Delete a pending approved email."""
    approved = get_object_or_404(ApprovedEmail, pk=pk)
    try:
        services.delete_approved_email(approved)
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        messages.success(request, f"Removed {approved.email} from approved emails.")
    return redirect("adminpanel:emails")


@staff_required
def admin_users(request):
    """List all users for admin management."""
    secret_flash = request.session.pop("secret_flash", None)
    users = User.objects.order_by("full_name", "email")
    return render(
        request,
        "adminpanel/users.html",
        {
            "users": users,
            "secret_flash": secret_flash,
        },
    )


@staff_required
@require_POST
def admin_user_toggle_active(request, pk):
    """Activate or deactivate a user account."""
    target_user = get_object_or_404(User, pk=pk)
    new_active = not target_user.is_active
    try:
        services.set_user_active(target_user, new_active, request.user)
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
    else:
        state_label = "activated" if new_active else "deactivated"
        messages.success(request, f"User {target_user.email} {state_label}.")
    return redirect("adminpanel:users")


@staff_required
@require_POST
def admin_user_reset_password(request, pk):
    """Set a temporary password for a user and flash it once."""
    target_user = get_object_or_404(User, pk=pk)
    temp_password = services.set_temporary_password(target_user)
    request.session["secret_flash"] = {
        "title": f"Temporary password for {target_user.email}",
        "secret": temp_password,
    }
    return redirect("adminpanel:users")
