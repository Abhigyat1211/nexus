from django.urls import path
from . import views

urlpatterns = [
    path("", views.Channels.as_view(), name="channels"),
    path("<int:channel_id>/", views.Channel.as_view(), name="channel"),
    path("<int:channel_id>/archive/", views.Archive.as_view(), name="archive"),
    path("<int:channel_id>/messages/", views.Messages.as_view(), name="messages"),
    path("<int:channel_id>/read-state/", views.ReadState.as_view(), name="channel-read"),
]
