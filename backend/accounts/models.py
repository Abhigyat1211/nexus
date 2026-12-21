from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models
from django.db.models.functions import Lower, Trim


class NexusUserManager(UserManager):
    @classmethod
    def normalize_email(cls, email):
        # Nexus treats the entire address as case-insensitive.
        return (email or "").strip().lower()


class User(AbstractUser):
    # AbstractUser retains username login and Django's password hashing.
    email = models.EmailField(unique=True)
    objects = NexusUserManager()

    class Meta(AbstractUser.Meta):
        constraints = [
            # The database protects against concurrent case-variant inserts.
            models.UniqueConstraint(Lower(Trim("email")), name="accounts_email_ci_unique"),
            models.CheckConstraint(
                condition=~models.Q(email__regex=r"^\s*$"), name="accounts_email_nonblank"
            ),
        ]

    def save(self, *args, **kwargs):
        self.email = type(self).objects.normalize_email(self.email)
        if not self.email:
            raise ValueError("Email is required.")
        super().save(*args, **kwargs)
