from django.db.models import Q
from rest_framework import mixins, status, viewsets
from rest_framework.response import Response

from ..models import AuditLog, Patient
from ..permissions import IsFrontDesk
from ..serializers import PatientSerializer, RegisterPatientSerializer
from ..services import provision_patient
from ..sms import normalize_phone
from .common import with_debug_password_link

MINIMUM_SEARCH_LENGTH = 2


class PatientViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = PatientSerializer
    permission_classes = [IsFrontDesk]

    def get_queryset(self):
        patients = Patient.objects.select_related('user').order_by('user__full_name')
        exact_phone_number = normalize_phone(self.request.query_params.get('phone'))
        search_text = self.request.query_params.get('q', '').strip()
        if exact_phone_number:
            return patients.filter(user__phone=exact_phone_number)
        if len(search_text) >= MINIMUM_SEARCH_LENGTH:
            return (
                patients.filter(appointments__hospital=self.request.user.hospital)
                .distinct()
                .filter(
                    Q(user__full_name__icontains=search_text)
                    | Q(user__phone__icontains=search_text)
                    | Q(user__email__icontains=search_text)
                )
            )
        return patients.none()

    def create(self, request):
        serializer = RegisterPatientSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        patient, password_link = provision_patient(serializer.validated_data)
        AuditLog.record(request.user, 'REGISTERED_PATIENT', 'Patient', patient.id, request.user.hospital)
        response_body = with_debug_password_link(PatientSerializer(patient).data, password_link)
        return Response(response_body, status=status.HTTP_201_CREATED)
