from django.db import connection
from rest_framework import mixins, status, viewsets
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ..models import AuditLog, UserRole
from ..serializers import AuditLogSerializer


class HealthView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    def get(self, request):
        try:
            connection.ensure_connection()
        except Exception:
            return Response({'status': 'unavailable'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({'status': 'ok'})


class AuditLogViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = AuditLogSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        current_user = self.request.user
        audit_logs = AuditLog.objects.select_related('actor').order_by('-timestamp')
        if current_user.role == UserRole.SUPER_ADMIN:
            return audit_logs
        if current_user.role == UserRole.HOSPITAL_ADMIN and current_user.hospital_id:
            return audit_logs.filter(hospital=current_user.hospital)
        return audit_logs.none()
