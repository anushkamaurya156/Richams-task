from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.functions import Lower


class UserManager(BaseUserManager):
    """Custom manager for User with email as the unique identifier."""

    use_in_migrations = True

    def _create_user(self, email, password, **extra_fields):
        if not email or not str(email).strip():
            raise ValueError("The Email field must be set.")
        email = str(email).strip().lower()
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")

        return self._create_user(email, password, **extra_fields)


class User(AbstractUser):
    """Custom User model using case-insensitive email instead of username."""

    username = None
    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=120)
    must_change_password = models.BooleanField(default=False)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    objects = UserManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                Lower("email"),
                name="unique_user_email_ci",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self.email or not str(self.email).strip():
            raise ValueError("The Email field must be set.")
        self.email = str(self.email).strip().lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.full_name or self.email


class ApprovedEmail(models.Model):
    """Pre-approved company email with a one-time invite code hash."""

    email = models.EmailField(unique=True)
    invite_code_hash = models.CharField(max_length=128)
    user = models.OneToOneField(
        User,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="approved_email_record",
    )
    added_by = models.ForeignKey(
        User,
        null=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                Lower("email"),
                name="unique_approved_email_ci",
            ),
        ]

    @property
    def is_registered(self):
        return self.user_id is not None

    def save(self, *args, **kwargs):
        if not self.email or not str(self.email).strip():
            raise ValueError("The Email field must be set.")
        self.email = str(self.email).strip().lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.email
