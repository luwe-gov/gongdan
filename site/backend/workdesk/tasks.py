from celery import shared_task
from django.db import OperationalError


@shared_task(ignore_result=True)
def scan_tickets():
    from .sla import scan
    scan()


@shared_task(ignore_result=True)
def poll_mail():
    from .mail import poll
    poll()


@shared_task(
    bind=True, ignore_result=True, acks_late=True, reject_on_worker_lost=True,
    autoretry_for=(OperationalError,), retry_backoff=True, max_retries=4,
)
def commit_history(self, batch_id):
    from .imports import commit
    from .models import ImportBatch

    try:
        commit(batch_id)
    except OperationalError:
        if self.request.retries >= self.max_retries:
            ImportBatch.objects.filter(pk=batch_id, status="queued").update(status="failed")
        raise
    except Exception:
        ImportBatch.objects.filter(pk=batch_id, status="queued").update(status="failed")
        raise


@shared_task(ignore_result=True)
def send_reset_mail(email):
    from .accounts import reset_mail
    reset_mail(email)
