import logging

from rest_framework.exceptions import APIException, ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler

logger = logging.getLogger(__name__)


class Conflict(APIException):
    status_code = 409
    default_code = "conflict"
    default_detail = "The operation conflicts with the current state."


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        logger.error("Unexpected API error in %s: %s",
                     type(context["view"]).__name__, type(exc).__name__)
        return Response({"code": "internal_error", "detail": "Unexpected error."}, status=500)

    # Preserve field errors and DRF headers such as Retry-After.
    if not isinstance(exc, ValidationError) and "detail" in response.data:
        detail = response.data["detail"]
        response.data = {"code": getattr(detail, "code", "error"), "detail": detail}
    return response
