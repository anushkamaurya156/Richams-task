from django import forms
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from django.core.exceptions import ValidationError


class EmailAuthenticationForm(AuthenticationForm):
    """Authentication form that uses email (stripped and lowercased)."""

    username = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(
            attrs={
                "autofocus": True,
                "class": "form-control",
                "placeholder": "you@company.com",
            }
        ),
    )
    password = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "autocomplete": "current-password",
                "class": "form-control",
            }
        ),
    )

    error_messages = {
        **AuthenticationForm.error_messages,
        "inactive": "This account has been deactivated. Contact the Admin.",
    }

    def clean_username(self):
        username = self.cleaned_data.get("username", "")
        return username.strip().lower()

    def clean(self):
        username = self.cleaned_data.get("username")
        password = self.cleaned_data.get("password")

        if username is not None and password:
            self.user_cache = authenticate(
                self.request, username=username, password=password
            )
            if self.user_cache is None:
                user_model = get_user_model()
                inactive_user = user_model.objects.filter(
                    email=username, is_active=False
                ).first()
                if inactive_user is not None and inactive_user.check_password(password):
                    raise ValidationError(
                        self.error_messages["inactive"],
                        code="inactive",
                    )
                raise self.get_invalid_login_error()
            self.confirm_login_allowed(self.user_cache)

        return self.cleaned_data


class RegisterForm(forms.Form):
    """Registration form for pre-approved emails with one-time invite codes."""

    email = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(
            attrs={
                "class": "form-control",
                "placeholder": "you@company.com",
                "autofocus": True,
            }
        ),
    )
    invite_code = forms.CharField(
        label="Invite code",
        max_length=20,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "XXXX-XXXX",
                "autocomplete": "off",
            }
        ),
    )
    full_name = forms.CharField(
        label="Full name",
        max_length=120,
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": "Full name",
            }
        ),
    )
    password1 = forms.CharField(
        label="Password",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "class": "form-control",
                "autocomplete": "new-password",
            }
        ),
    )
    password2 = forms.CharField(
        label="Confirm password",
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "class": "form-control",
                "autocomplete": "new-password",
            }
        ),
    )

    def clean_full_name(self):
        name = (self.cleaned_data.get("full_name") or "").strip()
        if not name:
            raise ValidationError("Full name is required.")
        return name

    def clean(self):
        cleaned = super().clean()
        password1 = cleaned.get("password1")
        password2 = cleaned.get("password2")
        if password1 and password2 and password1 != password2:
            self.add_error("password2", "Passwords do not match.")
        return cleaned


class ApprovedEmailForm(forms.Form):
    """Form for admins to approve an email address."""

    email = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(
            attrs={
                "class": "form-control",
                "placeholder": "colleague@company.com",
            }
        ),
    )


class StyledPasswordChangeForm(PasswordChangeForm):
    """PasswordChangeForm with Bootstrap form-control styling."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-control")
        if "new_password1" in self.fields:
            self.fields["new_password1"].help_text = ""
