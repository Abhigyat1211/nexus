from django.urls import path

from . import views

urlpatterns = [
    path("", views.TaskList.as_view(), name="task-list"),
    path("<int:task_id>/", views.TaskDetail.as_view(), name="task-detail"),
    path("<int:task_id>/start/", views.Start.as_view(), name="task-start"),
    path("<int:task_id>/submit/", views.Submit.as_view(), name="task-submit"),
    path("<int:task_id>/approve/", views.Approve.as_view(), name="task-approve"),
    path("<int:task_id>/reject/", views.Reject.as_view(), name="task-reject"),
    path("<int:task_id>/submissions/", views.SubmissionHistory.as_view(), name="submission-history"),
]
