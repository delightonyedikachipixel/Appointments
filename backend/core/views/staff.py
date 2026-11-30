from django.db import transaction
from django.db.models import ProtectedError
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from ..models import Appointment, AuditLog, Department, Doctor, User, UserRole
from ..notifications import cancel_booked_appointments
from ..permissions import IsHospitalAdmin
from ..serializers import (
    CreateDoctorSerializer,
    CreateReceptionistSerializer,
    DepartmentSerializer,
    DoctorSerializer,
    UserSerializer,
)
from ..services import provision_user
from .common import with_debug_password_link


class DepartmentViewSet(viewsets.ModelViewSet):
    serializer_class = DepartmentSerializer
    permission_classes = [IsHospitalAdmin]

    def get_queryset(self):
        return Department.objects.filter(hospital=self.request.user.hospital).order_by('name')

    def perform_create(self, serializer):
        hospital = self.request.user.hospital
        department = serializer.save(hospital=hospital)
        AuditLog.record(self.request.user, 'CREATED_DEPARTMENT', 'Department', department.id, hospital)

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response(
                {'detail': "Move this department's doctors first."}, status=status.HTTP_409_CONFLICT
            )


class DoctorViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet
):
    serializer_class = DoctorSerializer
    permission_classes = [IsHospitalAdmin]

    def get_queryset(self):
        return (
            Doctor.objects.filter(department__hospital=self.request.user.hospital)
            .select_related('user', 'department')
            .order_by('user__full_name')
        )

    def create(self, request):
        serializer = CreateDoctorSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        validated_data = serializer.validated_data
        hospital = request.user.hospital
        with transaction.atomic():
            doctor_user, password_link = provision_user(validated_data, UserRole.DOCTOR, hospital)
            doctor = Doctor.objects.create(
                user=doctor_user,
                department=validated_data['department'],
                specialization=validated_data['specialization'],
                license_number=validated_data['license_number'],
            )
        AuditLog.record(request.user, 'CREATED_DOCTOR', 'Doctor', doctor.id, hospital)
        response_body = with_debug_password_link(DoctorSerializer(doctor).data, password_link)
        return Response(response_body, status=status.HTTP_201_CREATED)


class ReceptionistViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = UserSerializer
    permission_classes = [IsHospitalAdmin]

    def get_queryset(self):
        return User.objects.filter(hospital=self.request.user.hospital, role=UserRole.RECEPTIONIST).order_by(
            'full_name'
        )

    def create(self, request):
        serializer = CreateReceptionistSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        hospital = request.user.hospital
        receptionist, password_link = provision_user(serializer.validated_data, UserRole.RECEPTIONIST, hospital)
        AuditLog.record(request.user, 'CREATED_RECEPTIONIST', 'User', receptionist.id, hospital)
        response_body = with_debug_password_link(UserSerializer(receptionist).data, password_link)
        return Response(response_body, status=status.HTTP_201_CREATED)


class StaffViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = UserSerializer
    permission_classes = [IsHospitalAdmin]

    def get_queryset(self):
        current_user = self.request.user
        return (
            User.objects.filter(hospital=current_user.hospital)
            .exclude(id=current_user.id)
            .order_by('role', 'full_name')
        )

    @action(detail=True, methods=['post'])
    def deactivate(self, request, pk=None):
        staff_member = self.get_object()
        staff_member.is_active = False
        staff_member.save(update_fields=['is_active'])
        cancelled_appointment_count = 0
        if staff_member.role == UserRole.DOCTOR:
            upcoming_appointments = Appointment.objects.filter(
                doctor__user=staff_member, date__gte=timezone.localdate()
            )
            cancelled_appointment_count = cancel_booked_appointments(
                upcoming_appointments, 'Cancelled, doctor unavailable'
            )
        AuditLog.record(request.user, 'DEACTIVATED_USER', 'User', staff_member.id, request.user.hospital)
        return Response({'detail': 'Deactivated.', 'cancelled_appointments': cancelled_appointment_count})

    @action(detail=True, methods=['post'])
    def reactivate(self, request, pk=None):
        staff_member = self.get_object()
        staff_member.is_active = True
        staff_member.save(update_fields=['is_active'])
        AuditLog.record(request.user, 'REACTIVATED_USER', 'User', staff_member.id, request.user.hospital)
        return Response({'detail': 'Reactivated.'})
