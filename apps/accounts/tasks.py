from smtplib import SMTPException

from celery import shared_task

from . import emails
from .models import User

RETRY = {"autoretry_for": (SMTPException, OSError), "retry_backoff": True, "max_retries": 3}


@shared_task(**RETRY)
def password_reset_email(email):
    for user in User.objects.filter(email__iexact=email, is_active=True):
        emails.send_password_reset(user)


@shared_task(**RETRY)
def verification_email(user_id):
    user = User.objects.filter(pk=user_id, is_active=True, email_verified_at__isnull=True).first()
    if user and user.email:
        emails.send_verification(user)
