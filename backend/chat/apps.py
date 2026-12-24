from django.apps import AppConfig


class ChatConfig(AppConfig):
    name = "chat"

    def ready(self):
        from . import live  # Register post-commit notification hints in API and worker processes.
