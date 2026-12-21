from django.contrib.auth import authenticate
from django.db import IntegrityError, transaction
from rest_framework.exceptions import AuthenticationFailed, ValidationError
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from .models import User


def register_user(**fields):
    try:
        with transaction.atomic():
            return User.objects.create_user(**fields)
    except IntegrityError as exc:
        # Concurrent registrations can race. Translate only known unique indexes.
        constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None)
        if constraint == "accounts_user_username_key":
            field = "username"
        elif constraint in {"accounts_user_email_key", "accounts_email_ci_unique"}:
            field = "email"
        else:
            raise
        raise ValidationError({field: ["Already in use."]}) from exc


def login_user(request, **credentials):
    user = authenticate(request=request, **credentials)
    if user is None:
        raise AuthenticationFailed("Invalid username or password.", "invalid_credentials")
    return user, RefreshToken.for_user(user)


@transaction.atomic
def rotate_refresh(raw):
    try:
        old = RefreshToken(raw)
        user = User.objects.get(pk=old["user_id"], is_active=True)
        # Only the request that creates the unique blacklist entry can rotate.
        # Issuing a replacement in the same transaction also protects rollback.
        _, created = old.blacklist()
        if not created:
            raise TokenError()
        return RefreshToken.for_user(user)
    except (TokenError, User.DoesNotExist, KeyError) as exc:
        raise AuthenticationFailed("Invalid or expired refresh token.", "invalid_refresh") from exc


def revoke_refresh(raw):
    if raw:
        try:
            RefreshToken(raw).blacklist()
        except TokenError:
            # Logout is idempotent for expired or previously revoked cookies.
            pass
