from celery import shared_task
from django.conf import settings
from django.core.management import call_command

from . import outbox, reminders


@shared_task
def deliver(event_id, token):
    outbox.consume(event_id, token)


@shared_task
def dispatch():
    return outbox.dispatch_batch(deliver.delay)


@shared_task(time_limit=600)
def remind():
    return reminders.scan()


@shared_task(time_limit=1800)
def maintain_files():
    if settings.PRIVATE_FILE_ROOT is not None:
        call_command("reconcile_files", "--apply")
