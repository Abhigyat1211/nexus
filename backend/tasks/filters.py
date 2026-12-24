from django.db.models import Case, Q, Value, When
from django_filters import rest_framework as filters
from rest_framework.exceptions import PermissionDenied, ValidationError

from common.pagination import validate_parameters
from workspaces.models import Role
from .selectors import collaborating, participating
from .dates import overdue_condition
from .models import Priority, Status, Task

ORDERS = ("created_at", "-created_at", "deadline", "-deadline", "priority", "-priority")
BOOL = (("true", "true"), ("false", "false"))


class TaskFilters(filters.FilterSet):
    search = filters.CharFilter(method="search_text")
    status = filters.ChoiceFilter(choices=Status.choices)
    priority = filters.ChoiceFilter(choices=Priority.choices)
    assignee = filters.CharFilter(field_name="assigned_to_id")
    deadline_from = filters.DateFilter(field_name="deadline", lookup_expr="gte")
    deadline_to = filters.DateFilter(field_name="deadline", lookup_expr="lte")
    blocked = filters.ChoiceFilter(choices=BOOL, method="filter_blocked")
    overdue = filters.ChoiceFilter(choices=BOOL, method="filter_overdue")
    assigned_to_me = filters.ChoiceFilter(choices=BOOL, method="filter_mine")
    participation = filters.ChoiceFilter(choices=[(s, s) for s in ("owned", "collaborating", "all_mine")],
                                         method="filter_participation")
    ordering = filters.ChoiceFilter(choices=[(key, key) for key in ORDERS], method="order_rows")

    class Meta:
        model = Task
        fields = []

    def __init__(self, params, rows, membership, today):
        super().__init__(data=params, queryset=rows)
        self.membership = membership
        self.today = today

    def search_text(self, rows, name, value):
        return rows.filter(Q(title__icontains=value) | Q(description__icontains=value))

    def filter_blocked(self, rows, name, value):
        return rows.filter(is_blocked=value == "true")

    def filter_overdue(self, rows, name, value):
        condition = overdue_condition(self.today)
        return rows.filter(condition if value == "true" else ~condition)

    def filter_participation(self, rows, name, value):
        uid = self.membership.user_id
        return rows.filter({"owned": Q(assigned_to_id=uid), "collaborating": Q(collaborating(uid)),
                            "all_mine": participating(uid)}[value])

    def filter_mine(self, rows, name, value):
        return rows.filter(assigned_to_id=self.membership.user_id) if value == "true" else rows

    def order_rows(self, rows, name, value):
        # ChoiceFilter validates the allowlist before we use the order expression.
        sign = "-" if value.startswith("-") else ""
        field = value.lstrip("-")
        if field == "priority":
            rows = rows.alias(priority_rank=Case(
                When(priority=Priority.HIGH, then=Value(3)),
                When(priority=Priority.MEDIUM, then=Value(2)),
                default=Value(1),
            ))
            field = "priority_rank"
        return rows.order_by(sign + field, sign + "id")

    def results(self):
        validate_parameters(self.data, self.filters)
        if "assignee" in self.data:
            if self.membership.role != Role.ADMIN:
                raise PermissionDenied("Only admins may filter by assignee.", "admin_required")
            value = self.data["assignee"]
            if not (value.isascii() and value.isdecimal() and len(value) <= 19 and 0 < int(value) < 2**63):
                raise ValidationError({"assignee": ["Expected a positive user ID."]})
        if not self.is_valid():
            raise ValidationError(self.errors)
        for field in ("deadline_from", "deadline_to"):
            if field in self.data and self.form.cleaned_data[field].isoformat() != self.data[field]:
                raise ValidationError({field: ["Use YYYY-MM-DD."]})
        start, end = (self.form.cleaned_data[field] for field in ("deadline_from", "deadline_to"))
        if start and end and start > end:
            raise ValidationError({"deadline_to": ["End date precedes start date."]})
        return self.qs
