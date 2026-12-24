from django.urls import path

from . import views

urlpatterns = [
    path("", views.Feed.as_view(), name="inbox"),
    path("unread-count/", views.Unread.as_view(), name="unread-count"),
    path("<int:notification_id>/read/", views.MarkRead.as_view(), name="read-notification"),
    path("read-all/", views.MarkAll.as_view(), name="read-all"),
    path("preferences/", views.Preferences.as_view(), name="preferences"),
]
