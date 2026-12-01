import secrets

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction

from accounts.models import ApprovedEmail

INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
TEMP_PASSWORD_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
INVALID_INVITE_MESSAGE = "Invalid email or invite code."

# Precomputed dummy hash used to keep timing similar when no matching row exists.
_DUMMY_INVITE_HASH = make_password("DUMMY-CODE")


def generate_invite_code() -> str:
    """Return an 8-character invite code formatted as XXXX-XXXX."""
    chars = "".join(secrets.choice(INVITE_ALPHABET) for _ in range(8))
    return f"{chars[:4]}-{chars[4:]}"


def normalize_code(raw: str) -> str:
    """Strip, uppercase, and remove hyphens and spaces from an invite code."""
    if raw is None:
        return ""
    return str(raw).strip().upper().replace("-", "").replace(" ", "")


@transaction.atomic
def add_approved_email(email: str, added_by) -> tuple[ApprovedEmail, str]:
    """Approve an email address and return (ApprovedEmail, plain_invite_code)."""
    normalized_email = (email or "").strip().lower()
    validate_email(normalized_email)

    User = get_user_model()
    if ApprovedEmail.objects.filter(email=normalized_email).exists():
        raise ValidationError("This email is already in the approved list.")
    if User.objects.filter(email=normalized_email).exists():
        raise ValidationError("A user with this email already exists.")

    plain_code = generate_invite_code()
    approved = ApprovedEmail.objects.create(
        email=normalized_email,
        invite_code_hash=make_password(normalize_code(plain_code)),
        added_by=added_by,
    )
    return approved, plain_code


@transaction.atomic
def regenerate_invite_code(approved: ApprovedEmail) -> str:
    """Generate a fresh invite code for a pending ApprovedEmail."""
    locked = ApprovedEmail.objects.select_for_update().get(pk=approved.pk)
    if locked.is_registered:
        raise ValidationError(
            "Cannot regenerate invite code for an already registered email."
        )

    plain_code = generate_invite_code()
    locked.invite_code_hash = make_password(normalize_code(plain_code))
    locked.save(update_fields=["invite_code_hash"])
    return plain_code


@transaction.atomic
def delete_approved_email(approved: ApprovedEmail) -> None:
    """Delete a pending ApprovedEmail."""
    locked = ApprovedEmail.objects.select_for_update().get(pk=approved.pk)
    if locked.is_registered:
        raise ValidationError("Cannot delete an already registered email.")
    locked.delete()


@transaction.atomic
def register_user(email: str, invite_code: str, full_name: str, password: str):
    """Verify invite code, validate password, create active User, and link ApprovedEmail."""
    normalized_email = (email or "").strip().lower()
    normalized_invite = normalize_code(invite_code)

    approved = (
        ApprovedEmail.objects.select_for_update()
        .filter(email=normalized_email, user__isnull=True)
        .first()
    )

    if approved is None:
        check_password(normalized_invite, _DUMMY_INVITE_HASH)
        raise ValidationError(INVALID_INVITE_MESSAGE)

    if not check_password(normalized_invite, approved.invite_code_hash):
        raise ValidationError(INVALID_INVITE_MESSAGE)

    cleaned_name = (full_name or "").strip()
    if not cleaned_name:
        raise ValidationError("Full name is required.")
    if len(cleaned_name) > 120:
        raise ValidationError("Full name must be 120 characters or fewer.")

    User = get_user_model()
    candidate = User(email=normalized_email, full_name=cleaned_name)
    validate_password(password, user=candidate)

    user = User.objects.create_user(
        email=normalized_email,
        password=password,
        full_name=cleaned_name,
        is_active=True,
    )
    approved.user = user
    approved.save(update_fields=["user"])
    return user


def set_temporary_password(user) -> str:
    """Assign a random 12-character temporary password and require change on next login."""
    temp_password = "".join(secrets.choice(TEMP_PASSWORD_ALPHABET) for _ in range(12))
    user.set_password(temp_password)
    user.must_change_password = True
    user.save(update_fields=["password", "must_change_password"])
    return temp_password


def set_user_active(user, active: bool, acting_user) -> None:
    """Activate or deactivate a user; an Admin cannot deactivate themselves."""
    if user.pk == acting_user.pk and not active:
        raise ValidationError("You cannot deactivate your own account.")
    user.is_active = bool(active)
    user.save(update_fields=["is_active"])
