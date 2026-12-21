from django.urls import path

from . import views

urlpatterns = [
    path("", views.WorkspaceList.as_view(), name="workspace-list"),
    path("<int:workspace_id>/", views.WorkspaceDetail.as_view(), name="workspace-detail"),
    path("<int:workspace_id>/members/", views.MemberList.as_view(), name="member-list"),
    path("<int:workspace_id>/members/<int:membership_id>/", views.MemberDetail.as_view(), name="member-detail"),
]
