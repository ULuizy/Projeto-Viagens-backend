"""Apaga a foto de perfil do storage quando o usuário é excluído (LGPD)."""

from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from . import avatars
from .models import User


@receiver(post_delete, sender=User)
def delete_avatar_files(sender, instance, **kwargs):
    if instance.avatar_hash:
        user_id, digest = instance.pk, instance.avatar_hash
        transaction.on_commit(lambda: avatars._delete_files(user_id, digest))
