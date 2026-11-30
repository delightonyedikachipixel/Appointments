from datetime import date

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from ..models import (
    Appointment,
    AppointmentStatus,
    AuditLog,
    BookingSource,
    HospitalStatus,
    Patient,
    UserRole,
)
from ..notifications import email_appointment_details, notify_patient
from ..permissions import (
    FRONT_DESK_ROLES,
    IsDoctor,
    IsFrontDesk,
    IsFrontDeskOrDoctor,
    IsPatientOrFrontDesk,
)
from ..scheduling import find_free_slot_end, has_slot_started
from ..serializers import AppointmentSerializer, BookAppointmentSerializer, RescheduleAppointmentSerializer

ACTION_PERMISSIONS = {
    'create': [IsPatientOrFrontDesk],
    'cancel': [IsPatientOrFrontDesk],
    'reschedule': [IsPatientOrFrontDesk],
    'check_in': [IsFrontDesk],
    'complete': [IsDoctor],
    'no_show': [IsFrontDeskOrDoctor],
    'email_details': [IsPatientOrFrontDesk],
}


class AppointmentViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = AppointmentSerializer

    def get_permissions(self):
        permission_classes = ACTION_PERMISSIONS.get(self.action, [IsAuthenticated])
        return [permission_class() for permission_class in permission_classes]

    def get_queryset(self):
        current_user = self.request.user
        appointments = Appointment.objects.select_related('doctor__user', 'patient__user', 'hospital').order_by(
            'date', 'start_time'
        )
        if current_user.role == UserRole.PATIENT:
            appointments = appointments.filter(patient__user=current_user)
        elif current_user.role == UserRole.DOCTOR:
            appointments = appointments.filter(doctor__user=current_user)
        elif current_user.role in FRONT_DESK_ROLES:
            appointments = appointments.filter(hospital=current_user.hospital)
        else:
            return appointments.none()
        query_parameters = self.request.query_params
        try:
            if query_parameters.get('date'):
                appointments = appointments.filter(date=date.fromisoformat(query_parameters['date']))
            if query_parameters.get('doctor'):
                appointments = appointments.filter(doctor_id=query_parameters['doctor'])
        except (ValueError, DjangoValidationError):
            return appointments.none()
        if query_parameters.get('status'):
            appointments = appointments.filter(status=query_parameters['status'].upper())
        return appointments

    def create(self, request):
        current_user = request.user
        serializer = BookAppointmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        booking_data = serializer.validated_data
        doctor = booking_data['doctor']
        hospital = doctor.department.hospital
        if hospital.status != HospitalStatus.ACTIVE or not doctor.user.is_active:
            return Response({'detail': 'Doctor not found.'}, status=status.HTTP_404_NOT_FOUND)

        if current_user.role in FRONT_DESK_ROLES:
            if hospital.id != current_user.hospital_id:
                return Response({'detail': 'Doctor not found.'}, status=status.HTTP_404_NOT_FOUND)
            patient = booking_data.get('patient')
            if not patient:
                return Response(
                    {'patient': ['Required for front-desk bookings.']}, status=status.HTTP_400_BAD_REQUEST
                )
            booking_source = booking_data.get('source', BookingSource.WALK_IN)
        else:
            patient = Patient.objects.filter(user=current_user).first()
            if not patient:
                return Response({'detail': 'No patient profile.'}, status=status.HTTP_400_BAD_REQUEST)
            booking_source = BookingSource.ONLINE

        if has_slot_started(booking_data['date'], booking_data['start_time']):
            return Response({'detail': 'That time has already passed.'}, status=status.HTTP_400_BAD_REQUEST)
        slot_end_time = find_free_slot_end(doctor, booking_data['date'], booking_data['start_time'])
        if slot_end_time is None:
            return Response({'detail': 'That time is not available.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            with transaction.atomic():
                appointment = Appointment.objects.create(
                    hospital=hospital,
                    doctor=doctor,
                    patient=patient,
                    created_by=current_user,
                    date=booking_data['date'],
                    start_time=booking_data['start_time'],
                    end_time=slot_end_time,
                    source=booking_source,
                    notes=booking_data.get('notes', ''),
                )
        except IntegrityError:
            return Response({'detail': 'That time was just taken.'}, status=status.HTTP_409_CONFLICT)
        AuditLog.record(current_user, 'BOOKED_APPOINTMENT', 'Appointment', appointment.id, hospital)
        notify_patient(appointment, 'Booked', include_calendar_invite=True)
        return Response(AppointmentSerializer(appointment).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        appointment = self.get_object()
        if appointment.status != AppointmentStatus.BOOKED:
            return Response(
                {'detail': 'Only booked appointments can be cancelled.'}, status=status.HTTP_400_BAD_REQUEST
            )
        appointment.status = AppointmentStatus.CANCELLED
        appointment.save()
        AuditLog.record(request.user, 'CANCELLED_APPOINTMENT', 'Appointment', appointment.id, appointment.hospital)
        notify_patient(appointment, 'Cancelled')
        return Response(AppointmentSerializer(appointment).data)

    @action(detail=True, methods=['post'])
    def reschedule(self, request, pk=None):
        appointment = self.get_object()
        if appointment.status != AppointmentStatus.BOOKED:
            return Response(
                {'detail': 'Only booked appointments can be rescheduled.'}, status=status.HTTP_400_BAD_REQUEST
            )
        serializer = RescheduleAppointmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_date = serializer.validated_data['date']
        new_start_time = serializer.validated_data['start_time']
        if has_slot_started(new_date, new_start_time):
            return Response({'detail': 'That time has already passed.'}, status=status.HTTP_400_BAD_REQUEST)
        new_end_time = find_free_slot_end(
            appointment.doctor, new_date, new_start_time, ignored_appointment_id=appointment.id
        )
        if new_end_time is None:
            return Response({'detail': 'That time is not available.'}, status=status.HTTP_400_BAD_REQUEST)
        appointment.date = new_date
        appointment.start_time = new_start_time
        appointment.end_time = new_end_time
        appointment.reminder_sent = False
        try:
            with transaction.atomic():
                appointment.save()
        except IntegrityError:
            return Response({'detail': 'That time was just taken.'}, status=status.HTTP_409_CONFLICT)
        AuditLog.record(
            request.user, 'RESCHEDULED_APPOINTMENT', 'Appointment', appointment.id, appointment.hospital
        )
        notify_patient(appointment, 'Rescheduled', include_calendar_invite=True)
        return Response(AppointmentSerializer(appointment).data)

    @action(detail=True, methods=['post'], url_path='check-in')
    def check_in(self, request, pk=None):
        appointment = self.get_object()
        if appointment.status != AppointmentStatus.BOOKED:
            return Response(
                {'detail': 'Only booked appointments can be checked in.'}, status=status.HTTP_400_BAD_REQUEST
            )
        appointment.status = AppointmentStatus.CHECKED_IN
        appointment.save()
        AuditLog.record(request.user, 'CHECKED_IN_PATIENT', 'Appointment', appointment.id, appointment.hospital)
        return Response(AppointmentSerializer(appointment).data)

    @action(detail=True, methods=['post'])
    def complete(self, request, pk=None):
        appointment = self.get_object()
        if appointment.status != AppointmentStatus.CHECKED_IN:
            return Response({'detail': 'Patient must be checked in first.'}, status=status.HTTP_400_BAD_REQUEST)
        appointment.status = AppointmentStatus.COMPLETED
        appointment.save()
        AuditLog.record(request.user, 'COMPLETED_APPOINTMENT', 'Appointment', appointment.id, appointment.hospital)
        return Response(AppointmentSerializer(appointment).data)

    @action(detail=True, methods=['post'], url_path='no-show')
    def no_show(self, request, pk=None):
        appointment = self.get_object()
        if appointment.status != AppointmentStatus.BOOKED:
            return Response(
                {'detail': 'Only booked appointments can be marked no-show.'}, status=status.HTTP_400_BAD_REQUEST
            )
        if not has_slot_started(appointment.date, appointment.start_time):
            return Response(
                {'detail': 'The appointment time has not passed yet.'}, status=status.HTTP_400_BAD_REQUEST
            )
        appointment.status = AppointmentStatus.NO_SHOW
        appointment.save()
        AuditLog.record(request.user, 'MARKED_NO_SHOW', 'Appointment', appointment.id, appointment.hospital)
        return Response(AppointmentSerializer(appointment).data)

    @action(detail=True, methods=['post'], url_path='email')
    def email_details(self, request, pk=None):
        appointment = self.get_object()
        email_appointment_details(
            appointment,
            'Details',
            include_calendar_invite=appointment.status in (AppointmentStatus.BOOKED, AppointmentStatus.CHECKED_IN),
        )
        recipient_email = appointment.patient.user.email
        return Response(
            {'detail': f'Appointment details are being emailed to {recipient_email}.'},
            status=status.HTTP_202_ACCEPTED,
        )
