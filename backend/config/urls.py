from django.conf import settings
from django.urls import include, path
from activity.views import ActivityList
from chat.views import Ticket
from common.demo import Demo
from dashboard.views import DashboardView

api_patterns = [
    path("demo/", Demo.as_view(), name="demo"),
    path("realtime/ticket/", Ticket.as_view(), name="socket-ticket"),
    path("workspaces/<int:workspace_id>/channels/", include("chat.urls")),
    path("notifications/", include("events.urls")),
    path("auth/", include("accounts.urls")),
    path("workspaces/", include("workspaces.urls")),
    path("workspaces/<int:workspace_id>/tasks/", include("tasks.urls")),
    path("workspaces/<int:workspace_id>/activity/", ActivityList.as_view(), name="workspace-activity"),
    path("workspaces/<int:workspace_id>/dashboard/", DashboardView.as_view(), name="dashboard"),
]
if settings.DEBUG:
    from common.health import health

    api_patterns.append(path("health/", health, name="health"))

urlpatterns = [path("api/v1/", include(api_patterns))]
if settings.ENABLE_API_DOCS:
    from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

    urlpatterns += [
        path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
        path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    ]
