from django.db.models import Q
from django.utils import timezone

from .models import Status


def business_today():
    return timezone.localdate(timezone=timezone.get_default_timezone())


def overdue_condition(today):
    # A due date is inclusive. Approved work never becomes overdue.
    return Q(deadline__lt=today) & ~Q(status=Status.APPROVED)


def is_overdue(task, today):
    return task.deadline < today and task.status != Status.APPROVED
