from django.utils import timezone

from .models import Notification

MAX_LISTED = 30


def notify_search_finished(job):
    """Avisa o dono da viagem que a pesquisa terminou (com o resultado real da busca)."""
    trip = job.trip
    kinds = {
        "completed": (Notification.Kind.SEARCH_COMPLETED, "Pesquisa concluída"),
        "partial": (Notification.Kind.SEARCH_PARTIAL, "Pesquisa concluída com falhas"),
        "failed": (Notification.Kind.SEARCH_FAILED, "Não foi possível concluir a pesquisa"),
    }
    if job.status not in kinds:
        return None
    kind, title = kinds[job.status]
    body = (
        f"{job.offers_count} opções para {trip.destination}."
        if job.offers_count
        else f"Nenhuma opção encontrada para {trip.destination}."
    )
    return Notification.objects.create(
        user=trip.user,
        kind=kind,
        title=title,
        body=body,
        link=f"/viagens/{trip.pk}/pesquisa?pesquisa={job.pk}",
    )


def mark_all_read(user):
    return Notification.objects.filter(user=user, read_at__isnull=True).update(read_at=timezone.now())
