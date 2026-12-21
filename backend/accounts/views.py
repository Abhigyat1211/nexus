from time import time

from django.conf import settings
from django.middleware.csrf import get_token, rotate_token
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from drf_spectacular.utils import extend_schema
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from common.throttles import ScopedThrottle
from . import services
from .serializers import (
    AccessResponse, Credentials, CsrfResponse, LoginResponse,
    PrivateUserSerializer, Registration, StrictInput,
)

COOKIE = "refresh_token"


def set_refresh_cookie(response, token=None):
    # Omitting Domain keeps the cookie host-only. Logout uses the same scope.
    response.set_cookie(
        COOKIE, str(token) if token else "",
        max_age=max(0, token["exp"] - int(time())) if token else 0,
        path="/api/v1/auth/", httponly=True, samesite="Lax",
        secure=settings.REFRESH_COOKIE_SECURE,
    )
    return response


@method_decorator(never_cache, name="dispatch")
class AuthView(APIView):
    parser_classes = [JSONParser]


class PublicAuthView(AuthView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedThrottle]
    input_class = StrictInput

    def get_authenticate_header(self, request):
        # DRF otherwise converts AuthenticationFailed to 403 on public views.
        return "Bearer"

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if request.method == "POST":
            # APIView is csrf_exempt. Run Django's origin and token checks explicitly.
            if not request.headers.get("X-CSRFToken"):
                raise PermissionDenied("CSRF header required.", "csrf_failed")
            try:
                SessionAuthentication().enforce_csrf(request)
            except PermissionDenied as exc:
                raise PermissionDenied("CSRF check failed.", "csrf_failed") from exc
            serializer = self.input_class(data=request.data)
            serializer.is_valid(raise_exception=True)
            self.validated = serializer.validated_data


class CsrfView(PublicAuthView):
    throttle_scope = "csrf"

    @extend_schema(responses=CsrfResponse)
    def get(self, request):
        return Response({"csrf_token": get_token(request)})


class RegisterView(PublicAuthView):
    throttle_scope = "register"
    input_class = Registration

    @extend_schema(request=Registration, responses={201: PrivateUserSerializer})
    def post(self, request):
        user = services.register_user(**self.validated)
        return Response(PrivateUserSerializer(user).data, status=201)


class LoginView(PublicAuthView):
    throttle_scope = "login"
    input_class = Credentials

    @extend_schema(request=Credentials, responses=LoginResponse)
    def post(self, request):
        user, refresh = services.login_user(request, **self.validated)
        rotate_token(request)
        response = Response({
            "access": str(refresh.access_token),
            "user": PrivateUserSerializer(user).data,
            "csrf_token": get_token(request),
        })
        return set_refresh_cookie(response, refresh)


class RefreshView(PublicAuthView):
    throttle_scope = "refresh"

    @extend_schema(request=None, responses=AccessResponse)
    def post(self, request):
        refresh = services.rotate_refresh(request.COOKIES.get(COOKIE, ""))
        return set_refresh_cookie(Response({"access": str(refresh.access_token)}), refresh)


class LogoutView(PublicAuthView):
    throttle_scope = "logout"

    @extend_schema(request=None, responses={204: None})
    def post(self, request):
        services.revoke_refresh(request.COOKIES.get(COOKIE))
        return set_refresh_cookie(Response(status=204))


class MeView(AuthView):
    @extend_schema(responses=PrivateUserSerializer)
    def get(self, request):
        return Response(PrivateUserSerializer(request.user).data)
