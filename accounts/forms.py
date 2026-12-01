from django import forms
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.forms import AuthenticationForm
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
