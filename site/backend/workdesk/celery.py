import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "workdesk.settings")

app = Celery("workdesk")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
app.conf.beat_schedule = {
    "scan-ticket-reminders": {"task": "workdesk.tasks.scan_tickets", "schedule": 60.0},
    "poll-ticket-mail": {"task": "workdesk.tasks.poll_mail", "schedule": 60.0},
}

