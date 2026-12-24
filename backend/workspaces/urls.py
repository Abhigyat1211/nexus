from django.urls import path

from tasks.views import DependencyGraph
from . import views

urlpatterns = [
    path("<int:workspace_id>/dependency-graph/", DependencyGraph.as_view(), name="dependency-graph"),
    path("", views.WorkspaceList.as_view(), name="workspace-list"),
    path("<int:workspace_id>/", views.WorkspaceDetail.as_view(), name="workspace-detail"),
    path("<int:workspace_id>/members/", views.MemberList.as_view(), name="member-list"),
    path("<int:workspace_id>/members/<int:membership_id>/", views.MemberDetail.as_view(), name="member-detail"),
]
