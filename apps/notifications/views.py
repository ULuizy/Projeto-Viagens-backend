from drf_spectacular.utils import extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import NotificationListSerializer, NotificationSerializer
from .services import MAX_LISTED, mark_all_read


@extend_schema(tags=["notifications"])
class NotificationListView(APIView):
    @extend_schema(summary="Notificações recentes e contagem de não lidas", responses=NotificationListSerializer)
    def get(self, request):
        qs = request.user.notifications.all()
        return Response({
            "unread_count": qs.filter(read_at__isnull=True).count(),
            "results": NotificationSerializer(qs[:MAX_LISTED], many=True).data,
        })


@extend_schema(tags=["notifications"])
class NotificationReadView(APIView):
    @extend_schema(summary="Marcar todas como lidas", request=None, responses={204: None})
    def post(self, request):
        mark_all_read(request.user)
        return Response(status=204)
