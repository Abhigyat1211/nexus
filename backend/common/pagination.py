from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.pagination import CursorPagination, PageNumberPagination
from rest_framework.exceptions import ValidationError


def validate_parameters(params, filters):
    allowed = {"page", "page_size", *filters}
    for key, values in params.lists():
        if key not in allowed or len(values) != 1 or not values[0].strip():
            raise ValidationError({key: ["Unknown, repeated or empty parameter."]})


class NexusPagination(PageNumberPagination):
    # Bound response size even when clients request larger pages.
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100

    def paginate_queryset(self, queryset, request, view=None):
        validate_parameters(request.query_params, getattr(view, "query_fields", ()))
        for key in ("page", "page_size"):
            value = request.query_params.get(key, "1")
            if not (value.isascii() and value.isdecimal() and len(value) <= 19 and int(value) >= 1):
                raise ValidationError({key: ["Expected a positive integer."]})
        return super().paginate_queryset(queryset, request, view)

    def get_schema_operation_parameters(self, view):
        params = super().get_schema_operation_parameters(view)
        for param in params:
            param["schema"]["minimum"] = 1
            if param["name"] == "page_size":
                param["schema"].update(default=self.page_size, maximum=self.max_page_size)
        return params


class CreatedCursor(CursorPagination):
    ordering = ("-created_at", "-id")
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100

    def paginate_queryset(self, queryset, request, view=None):
        validate_parameters(request.query_params, {"cursor"})
        size = request.query_params.get("page_size", "20")
        if not (size.isascii() and size.isdecimal() and len(size) <= 19 and int(size) > 0):
            raise ValidationError({"page_size": ["Expected a positive integer."]})
        try:
            return super().paginate_queryset(queryset, request, view)
        except (DjangoValidationError, OverflowError) as exc:
            raise ValidationError({"cursor": ["Invalid position."]}) from exc
