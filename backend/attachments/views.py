import logging
from io import BytesIO

from django.conf import settings
from django.core.exceptions import RequestDataTooBig, TooManyFilesSent, TooManyFieldsSent
from django.http import FileResponse
from django.http.multipartparser import MultiPartParser as DjangoMultipart
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import ParseError, ValidationError
from rest_framework.generics import GenericAPIView, ListAPIView
from rest_framework.parsers import DataAndFiles, MultiPartParser
from rest_framework.response import Response

from common.errors import Conflict
from common.throttles import GeneralThrottle, ScopedThrottle
from common.pagination import CreatedCursor
from tasks.selectors import task_detail
from . import services, storage
from .models import Attachment, State
from .serializers import FileOutput, UploadInput


class FilenameParser(DjangoMultipart):
    def sanitize_file_name(self, name):
        # Reject traversal instead of silently stripping a supplied directory.
        cleaned = super().sanitize_file_name(name)
        if not cleaned or cleaned != name or not storage.safe_name(cleaned):
            raise ValidationError({"file": ["Invalid filename."]})
        return cleaned


class UploadParser(MultiPartParser):
    def parse(self, stream, media_type=None, parser_context=None):
        from django.http.multipartparser import MultiPartParserError
        request = parser_context["request"]
        try:
            parser = FilenameParser(request.META.copy(), stream, request.upload_handlers, parser_context["encoding"])
            return DataAndFiles(*parser.parse())
        except MultiPartParserError as exc:
            raise ParseError("Malformed multipart body.") from exc


class ScopedFiles:
    serializer_class = FileOutput
    queryset = Attachment.objects.none()

    def initial(self, request, workspace_id, task_id, **kwargs):
        self.throttle_scope = "upload" if request.method == "POST" else None
        super().initial(request, workspace_id, task_id, **kwargs)
        self.task = task_detail(request.user, workspace_id, task_id)

    def lookup(self, attachment_id):
        return get_object_or_404(services.visible(self.task), pk=attachment_id)


class Drafts(ScopedFiles, ListAPIView):
    parser_classes = [UploadParser]
    throttle_classes = [GeneralThrottle, ScopedThrottle]
    pagination_class = CreatedCursor

    def get_queryset(self):
        return services.visible(self.task).filter(linked=False)

    @extend_schema(request=UploadInput, responses={200: FileOutput, 201: FileOutput, 202: FileOutput})
    def post(self, request, **kwargs):
        """IN_PROGRESS participants only. Retry identical bytes and metadata with the same UUID."""
        services.check_upload(self.task, request.user.pk)
        if int(request.META.get("CONTENT_LENGTH") or 0) > settings.MAX_FILE_BYTES + 65536:
            raise storage.TooLarge()
        try:
            data = request.data
        except (RequestDataTooBig, TooManyFilesSent, TooManyFieldsSent):
            raise storage.TooLarge()
        if set(data) != {"file", "client_upload_id"} or any(len(data.getlist(k)) != 1 for k in data):
            raise ValidationError({"file": ["Provide one file and one client_upload_id."]})
        form = UploadInput(data=data)
        form.is_valid(raise_exception=True)
        row, created = services.upload(request.user, **kwargs, **form.validated_data)
        status = 202 if row.status == State.PENDING else 201 if created and row.status == State.READY else 200
        return Response(FileOutput(row).data, status=status)


class FileDetail(ScopedFiles, GenericAPIView):
    def get(self, request, attachment_id, **kwargs):
        return Response(FileOutput(self.lookup(attachment_id)).data)

    @extend_schema(responses={204: None})
    def delete(self, request, **kwargs):
        """Admin or uploader. Only unlinked drafts on IN_PROGRESS tasks."""
        services.remove(request.user, **kwargs)
        return Response(status=204)


class Download(ScopedFiles, GenericAPIView):
    @extend_schema(responses={(200, "application/octet-stream"): OpenApiTypes.BINARY})
    def get(self, request, attachment_id, **kwargs):
        """Recheck current task access and integrity before serving private bytes."""
        row = self.lookup(attachment_id)
        if row.status != State.READY:
            raise Conflict("File is not ready.", "attachment_not_ready")
        try:
            data = storage.verified(row)
        except OSError as exc:
            logging.getLogger(__name__).error("Private object missing or corrupt for attachment %s", row.pk)
            raise storage.Unavailable() from exc
        response = FileResponse(BytesIO(data), as_attachment=True, filename=row.original_name,
                                content_type="application/octet-stream")
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'; sandbox"
        return response
