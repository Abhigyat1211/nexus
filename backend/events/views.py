from django.core import signing
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from drf_spectacular.utils import extend_schema, extend_schema_field
from rest_framework import serializers as s
from rest_framework.generics import GenericAPIView
from rest_framework.response import Response

from common.serializers import StrictInput
from .inbox import preferences, visible
from .models import Category, EventType, Notification, NotificationPreference


class WorkspaceSummary(s.Serializer):
    id = s.IntegerField()
    name = s.CharField()


class Target(s.Serializer):
    type = s.CharField()
    id = s.CharField()
    workspace_id = s.IntegerField()
    task_id = s.IntegerField(allow_null=True)
    message_id = s.IntegerField(allow_null=True)
    submission_id = s.IntegerField(allow_null=True)


class Alert(s.ModelSerializer):
    workspace = WorkspaceSummary()
    type = s.ChoiceField(source="notification_type", choices=EventType.choices)
    title = s.SerializerMethodField()
    body = s.SerializerMethodField()
    target = s.SerializerMethodField()

    def get_title(self, row) -> str:
        if row.notification_type == EventType.DEADLINE_APPROACHING:
            return "Due " + row.event.payload["period"]
        return {
            EventType.CHAT_MENTIONED: "You were mentioned in chat",
            EventType.MEMBER_ADDED: "You joined a workspace",
            EventType.OWNER_CHANGED: "Task assigned to you",
            EventType.COMMENT_MENTIONED: "You were mentioned in a comment",
            EventType.COLLABORATOR_ADDED: "You were added as a collaborator",
            EventType.TASK_UNBLOCKED: "Task ready to start",
            EventType.TASK_SUBMITTED: "Submission ready for review",
        }.get(row.notification_type, EventType(row.notification_type).label)

    def get_body(self, row) -> str:
        # Titles come from authorized live resources. Never serialize raw event payloads.
        if row.channel_id:
            return "#" + row.channel.name
        return row.task.title if row.task_id else row.workspace.name

    @extend_schema_field(Target)
    def get_target(self, row):
        return dict(type=row.target_type, id=row.target_id, workspace_id=row.workspace_id, task_id=row.task_id,
                    message_id=int(row.event.aggregate_id) if row.channel_id else None,
                    submission_id=row.event.payload.get("submission_id"))

    class Meta:
        model = Notification
        fields = ("id", "workspace", "type", "title", "body", "created_at", "read_at", "target")


class Page(s.Serializer):
    next_cursor = s.CharField(allow_null=True)
    has_more = s.BooleanField()
    results = Alert(many=True)


class Scope(s.Serializer):
    workspace_id = s.IntegerField(min_value=1, max_value=2**63-1, required=False)


class Filters(Scope):
    cursor = s.CharField(required=False, max_length=512)
    unread = s.BooleanField(required=False)
    type = s.ChoiceField(choices=EventType.choices, required=False)
    page_size = s.IntegerField(min_value=1, max_value=100, default=20)


class Cutoff(StrictInput):
    workspace_id = s.IntegerField(min_value=1, max_value=2**63-1, required=False)
    through_id = s.IntegerField(min_value=1, max_value=2**63-1)


class Count(s.Serializer):
    unread_count = s.IntegerField()


class Updated(Count):
    updated = s.IntegerField()


class Options(s.Serializer):
    MENTIONS = s.BooleanField()
    DEADLINE_REMINDERS = s.BooleanField()
    OVERDUE_REMINDERS = s.BooleanField()


def query(request, schema):
    params = request.query_params
    form = schema(data=params.dict())
    for name, values in params.lists():
        if (name not in form.fields or len(values) != 1 or not values[0].strip()
                or name == "unread" and values[0] not in ("true", "false")
                or name in ("workspace_id", "page_size") and not values[0].isdecimal()):
            raise s.ValidationError({name: ["Invalid query parameter."]})
    form.is_valid(raise_exception=True)
    return form.validated_data


class Feed(GenericAPIView):
    serializer_class = Page
    pagination_class = None

    @extend_schema(parameters=[Filters], responses=Page)
    def get(self, request):
        """Authorized inbox. Pass next_cursor unchanged to continue newest first."""
        params = query(request, Filters)
        cursor = params.pop("cursor", None)
        size = params.pop("page_size")
        rows = visible(request.user, **params)
        if cursor:
            try:
                stamp, pk = signing.loads(cursor, salt="inbox")
                stamp = parse_datetime(stamp)
            except (signing.BadSignature, ValueError, TypeError):
                raise s.ValidationError({"cursor": ["Invalid cursor."]})
            rows = rows.filter(Q(created_at__lt=stamp) | Q(created_at=stamp, pk__lt=pk))
        page = list(rows.order_by("-created_at", "-id")[:size + 1])
        more = len(page) > size
        last = page[size - 1] if more else None
        next_cursor = signing.dumps([last.created_at.isoformat(), last.pk], salt="inbox") if more else None
        return Response(dict(results=Alert(page[:size], many=True).data, next_cursor=next_cursor, has_more=more))


class Unread(GenericAPIView):
    serializer_class = Count

    @extend_schema(parameters=[Scope])
    def get(self, request):
        return Response({"unread_count": visible(request.user, unread=True, **query(request, Scope)).count()})


class MarkRead(GenericAPIView):
    serializer_class = Alert
    queryset = Notification.objects.none()

    @extend_schema(request=None, responses=Alert)
    def post(self, request, notification_id):
        """Mark a visible alert read. Repeats preserve the original timestamp."""
        StrictInput(data=request.data).is_valid(raise_exception=True)
        rows = visible(request.user).filter(pk=notification_id)
        rows.filter(read_at=None).update(read_at=timezone.now())
        return Response(Alert(get_object_or_404(rows)).data)


class MarkAll(GenericAPIView):
    serializer_class = Updated

    @extend_schema(request=Cutoff, responses=Updated)
    def post(self, request):
        """Mark visible alerts up to and including through_id, optionally within a workspace."""
        form = Cutoff(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        rows = visible(request.user, workspace_id=data.get("workspace_id"), unread=True)
        updated = rows.filter(pk__lte=data["through_id"]).update(read_at=timezone.now())
        return Response(dict(updated=updated, unread_count=rows.count()))


class Preferences(GenericAPIView):
    serializer_class = Options

    def get(self, request):
        return Response(preferences(request.user))

    @transaction.atomic
    def put(self, request):
        """Replace optional categories. Required workflow notifications are always enabled."""
        data = request.data
        if (not isinstance(data, dict) or set(data) != set(Category.values)
                or any(type(value) is not bool for value in data.values())):
            raise s.ValidationError({"preferences": ["Supply all three categories as JSON booleans."]})
        for category in Category.values:
            NotificationPreference.objects.update_or_create(user=request.user, category=category,
                                                            defaults={"enabled": data[category]})
        return Response(preferences(request.user))
