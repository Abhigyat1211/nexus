from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from common.serializers import StrictInput
from .models import User


class PublicUserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("id", "username", "first_name", "last_name")
        read_only_fields = fields


class PrivateUserSerializer(PublicUserSerializer):
    class Meta(PublicUserSerializer.Meta):
        fields = PublicUserSerializer.Meta.fields + ("email",)
        read_only_fields = fields


class Credentials(StrictInput):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, trim_whitespace=False)


class Registration(Credentials):
    email = serializers.EmailField(max_length=254)
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True)

    def validate_username(self, value):
        return User._meta.get_field("username").clean(User.normalize_username(value), None)

    def validate_email(self, value):
        return User.objects.normalize_email(value)

    def validate(self, attrs):
        # Similarity validators need the prospective user's name and email.
        candidate = User(**{k: v for k, v in attrs.items() if k != "password"})
        try:
            validate_password(attrs["password"], candidate)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": exc.messages}) from exc
        return attrs


class CsrfResponse(serializers.Serializer):
    csrf_token = serializers.CharField()


class AccessResponse(serializers.Serializer):
    access = serializers.CharField()


class LoginResponse(AccessResponse):
    user = PrivateUserSerializer()
    csrf_token = serializers.CharField()
