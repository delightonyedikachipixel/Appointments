from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from ..models import AuditLog, Doctor, Hospital, HospitalStatus, UserRole
from ..permissions import IsSuperAdmin
from ..serializers import CreateHospitalAdminSerializer, HospitalSerializer, UserSerializer
from ..services import provision_user
from .common import with_debug_password_link

MINIMUM_SEARCH_LENGTH = 2
MAXIMUM_SEARCH_RESULTS = 20


class HospitalViewSet(
    mixins.CreateModelMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    serializer_class = HospitalSerializer

    def get_queryset(self):
        hospitals = Hospital.objects.all().order_by('-created_at')
        requested_status = self.request.query_params.get('status')
        return hospitals.filter(status=requested_status.upper()) if requested_status else hospitals

    def get_permissions(self):
        if self.action == 'create':
            return [AllowAny()]
        return [IsSuperAdmin()]

    def get_throttles(self):
        if self.action == 'create':
            self.throttle_scope = 'public_signup'
        return super().get_throttles()

    def change_status(self, request, transition_name, audit_action):
        hospital = self.get_object()
        getattr(hospital, transition_name)()
        AuditLog.record(request.user, audit_action, 'Hospital', hospital.id, hospital)
        return Response(HospitalSerializer(hospital).data)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        return self.change_status(request, 'approve', 'APPROVED_HOSPITAL')

    @action(detail=True, methods=['post'])
    def suspend(self, request, pk=None):
        return self.change_status(request, 'suspend', 'SUSPENDED_HOSPITAL')

    @action(detail=True, methods=['post'])
    def reactivate(self, request, pk=None):
        return self.change_status(request, 'reactivate', 'REACTIVATED_HOSPITAL')

    @action(detail=True, methods=['post'], url_path='create-admin')
    def create_admin(self, request, pk=None):
        hospital = self.get_object()
        if hospital.status != HospitalStatus.ACTIVE:
            return Response({'detail': 'Approve the hospital first.'}, status=status.HTTP_400_BAD_REQUEST)
        serializer = CreateHospitalAdminSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        admin_user, password_link = provision_user(serializer.validated_data, UserRole.HOSPITAL_ADMIN, hospital)
        AuditLog.record(request.user, 'CREATED_HOSPITAL_ADMIN', 'User', admin_user.id, hospital)
        response_body = with_debug_password_link(UserSerializer(admin_user).data, password_link)
        return Response(response_body, status=status.HTTP_201_CREATED)


class HospitalLookupView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        requested_code = request.query_params.get('code', '').strip()
        search_text = request.query_params.get('q', '').strip()
        active_hospitals = Hospital.objects.filter(status=HospitalStatus.ACTIVE)
        if requested_code:
            return self.describe_hospital(active_hospitals.filter(code__iexact=requested_code).first())
        if len(search_text) >= MINIMUM_SEARCH_LENGTH:
            matching_hospitals = active_hospitals.filter(name__icontains=search_text)[:MAXIMUM_SEARCH_RESULTS]
            return Response(
                [
                    {'id': hospital.id, 'code': hospital.code, 'name': hospital.name, 'address': hospital.address}
                    for hospital in matching_hospitals
                ]
            )
        return Response({'detail': 'Use ?code=HSP-XXXXXX or ?q=name.'}, status=status.HTTP_400_BAD_REQUEST)

    def describe_hospital(self, hospital):
        if not hospital:
            return Response({'detail': 'Hospital not found.'}, status=status.HTTP_404_NOT_FOUND)
        departments = [
            {
                'id': department.id,
                'name': department.name,
                'doctors': [
                    {
                        'id': doctor.id,
                        'full_name': doctor.user.full_name,
                        'specialization': doctor.specialization,
                    }
                    for doctor in Doctor.objects.filter(department=department, user__is_active=True).select_related(
                        'user'
                    )
                ],
            }
            for department in hospital.departments.all()
        ]
        return Response(
            {
                'id': hospital.id,
                'code': hospital.code,
                'name': hospital.name,
                'address': hospital.address,
                'phone': hospital.phone,
                'departments': departments,
            }
        )
