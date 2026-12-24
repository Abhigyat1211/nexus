from drf_spectacular.utils import extend_schema, OpenApiParameter
from rest_framework.exceptions import ValidationError
from rest_framework.generics import GenericAPIView, ListAPIView
from rest_framework.parsers import JSONParser
from rest_framework.response import Response
from rest_framework.throttling import BaseThrottle

from common.serializers import StrictInput
from . import limits, serializers as forms, services
from .models import ChatChannel


class Channels(ListAPIView):
    serializer_class = forms.ChannelOutput
    queryset = ChatChannel.objects.none()
    query_fields = ("include_archived",)

    @extend_schema(parameters=[OpenApiParameter("include_archived", bool)])
    def get(self, request, **kwargs):
        return super().get(request, **kwargs)

    def get_queryset(self):
        rows = services.channels(self.request.user, **self.kwargs)
        include = self.request.query_params.get("include_archived", "false")
        if include not in ("true", "false"):
            raise ValidationError({"include_archived": ["Use true or false."]})
        return rows if include == "true" else rows.filter(archived_at=None)

    @extend_schema(request=forms.ChannelInput, responses={201: forms.ChannelOutput})
    def post(self, request, **kwargs):
        """Admin only. All current members can read channel history."""
        form = forms.ChannelInput(data=request.data)
        form.is_valid(raise_exception=True)
        row = services.manage(request.user, **kwargs, **form.validated_data)
        return Response(self.get_serializer(row).data, status=201)


class Channel(GenericAPIView):
    serializer_class = forms.ChannelOutput
    queryset = ChatChannel.objects.none()

    @extend_schema(request=forms.ChannelInput, responses=forms.ChannelOutput)
    def patch(self, request, **kwargs):
        """Admin only. General cannot be renamed."""
        form = forms.ChannelInput(data=request.data, partial=True)
        form.is_valid(raise_exception=True)
        if not form.validated_data:
            raise ValidationError({"channel": ["Provide name or description."]})
        row = services.manage(request.user, **kwargs, **form.validated_data)
        return Response(self.get_serializer(row).data)


class Archive(GenericAPIView):
    serializer_class = forms.ChannelOutput
    queryset = ChatChannel.objects.none()

    @extend_schema(request=None, responses=forms.ChannelOutput)
    def post(self, request, **kwargs):
        """Admin only. Archive permanently preserves readable history."""
        StrictInput(data=request.data).is_valid(raise_exception=True)
        return Response(self.get_serializer(services.manage(request.user, archive=True, **kwargs)).data)


class Messages(GenericAPIView):
    serializer_class = forms.History
    pagination_class = None
    parser_classes = [JSONParser]

    @extend_schema(parameters=[forms.HistoryParams], responses=forms.History)
    def get(self, request, **kwargs):
        """Newest first by default. Use after_sequence for ascending catch-up, before_sequence for older history."""
        query = request.query_params
        form = forms.HistoryParams(data=query.dict())
        for key, values in query.lists():
            if key not in form.fields or len(values) != 1 or not values[0].isascii() or not values[0].isdigit():
                raise ValidationError({key: ["Expected a single numeric parameter."]})
        form.is_valid(raise_exception=True)
        return Response(services.history(request.user, **kwargs, **form.validated_data))

    @extend_schema(request=forms.SendInput, responses={200: forms.MessageOutput, 201: forms.MessageOutput})
    def post(self, request, **kwargs):
        """All current members can read this text. Use the same client_message_id when retrying."""
        row, created = services.send(request.user, data=request.data, **kwargs)
        return Response(row, status=201 if created else 200)


class ReadState(GenericAPIView):
    serializer_class = forms.Cursor

    @extend_schema(request=forms.ReadInput, responses=forms.Cursor)
    def put(self, request, **kwargs):
        """Advance the cursor through the last rendered sequence. Future sequences are rejected."""
        form = forms.ReadInput(data=request.data)
        form.is_valid(raise_exception=True)
        row = services.mark_read(request.user, **kwargs, **form.validated_data)
        return Response(self.get_serializer(row).data)


class Ticket(GenericAPIView):
    serializer_class = forms.TicketOutput

    @extend_schema(request=None, responses={201: forms.TicketOutput})
    def post(self, request):
        """Single-use ticket valid up to 30 seconds. Send only in the first WebSocket frame."""
        StrictInput(data=request.data).is_valid(raise_exception=True)
        data = limits.issue(request.user.pk, request.auth["exp"], BaseThrottle().get_ident(request))
        return Response(self.get_serializer(data).data, status=201, headers={"Cache-Control": "no-store"})
