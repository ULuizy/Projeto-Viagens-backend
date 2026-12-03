from django.db.models.signals import pre_delete
from django.dispatch import receiver

from apps.accounts.models import User

from . import services


@receiver(pre_delete, sender=User)
def cancel_billing_before_deleting_user(sender, instance, **kwargs):
    """Vale também para exclusão pelo admin."""
    services.cancel_everything(instance)
