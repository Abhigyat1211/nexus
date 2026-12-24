import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")
http = get_asgi_application()  # Initialize Django before importing model-backed consumers.

from channels.routing import ProtocolTypeRouter, URLRouter
from django.urls import path
from chat.consumer import Realtime

application = ProtocolTypeRouter({
    "http": http,
    "websocket": URLRouter([path("ws/v1/realtime/", Realtime.as_asgi())]),
})
