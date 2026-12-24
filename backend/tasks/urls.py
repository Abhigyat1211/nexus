from django.urls import path

from attachments.views import Drafts, FileDetail, Download
from comments.views import CommentList, CommentDetail
from . import views

urlpatterns = [
    path("<int:task_id>/attachments/", Drafts.as_view(), name="task-files"),
    path("<int:task_id>/attachments/<uuid:attachment_id>/", FileDetail.as_view(), name="file-detail"),
    path("<int:task_id>/attachments/<uuid:attachment_id>/download/", Download.as_view(), name="download-file"),
    path("<int:task_id>/dependencies/", views.Dependencies.as_view(), name="task-dependencies"),
    path("<int:task_id>/collaborators/", views.Collaborators.as_view(), name="collaborators"),
    path("<int:task_id>/comments/", CommentList.as_view(), name="comments"),
    path("<int:task_id>/comments/<int:comment_id>/", CommentDetail.as_view(), name="comment-detail"),
    path("", views.TaskList.as_view(), name="task-list"),
    path("<int:task_id>/", views.TaskDetail.as_view(), name="task-detail"),
    path("<int:task_id>/start/", views.Start.as_view(), name="task-start"),
    path("<int:task_id>/submit/", views.Submit.as_view(), name="task-submit"),
    path("<int:task_id>/approve/", views.Approve.as_view(), name="task-approve"),
    path("<int:task_id>/reject/", views.Reject.as_view(), name="task-reject"),
    path("<int:task_id>/submissions/", views.SubmissionHistory.as_view(), name="submission-history"),
]
