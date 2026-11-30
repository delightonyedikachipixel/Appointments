from datetime import date

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from ..models import Appointment, AuditLog, Doctor, DoctorSchedule, DoctorTimeOff, HospitalStatus
from ..notifications import cancel_booked_appointments
from ..permissions import IsDoctor, IsHospitalAdmin
from ..scheduling import list_free_start_times
from ..serializers import DoctorScheduleSerializer, DoctorTimeOffSerializer


class ScheduleViewSet(
    mixins.CreateModelMixin,
    mixins.ListModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = DoctorScheduleSerializer
    permission_classes = [IsHospitalAdmin]

    def get_queryset(self):
        return DoctorSchedule.objects.filter(
            doctor__department__hospital=self.request.user.hospital
        ).order_by('doctor_id', 'day_of_week', 'start_time')

    def perform_create(self, serializer):
        schedule = serializer.save()
        AuditLog.record(
            self.request.user, 'CREATED_SCHEDULE', 'DoctorSchedule', schedule.id, self.request.user.hospital
        )


class TimeOffViewSet(
    mixins.CreateModelMixin, mixins.ListModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet
):
    serializer_class = DoctorTimeOffSerializer
    permission_classes = [IsHospitalAdmin]

    def get_queryset(self):
        return DoctorTimeOff.objects.filter(
            doctor__department__hospital=self.request.user.hospital
        ).order_by('date')

    def perform_create(self, serializer):
        time_off = serializer.save()
        affected_appointments = Appointment.objects.filter(doctor=time_off.doctor, date=time_off.date)
        cancel_booked_appointments(affected_appointments, 'Cancelled, doctor unavailable')
        AuditLog.record(
            self.request.user, 'CREATED_TIME_OFF', 'DoctorTimeOff', time_off.id, self.request.user.hospital
        )


class SlotsView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            requested_date = date.fromisoformat(request.query_params.get('date', ''))
        except ValueError:
            return Response({'detail': 'Use date=YYYY-MM-DD.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            doctor = Doctor.objects.filter(
                id=request.query_params.get('doctor'),
                department__hospital__status=HospitalStatus.ACTIVE,
                user__is_active=True,
            ).first()
        except DjangoValidationError:
            doctor = None
        if not doctor:
            return Response({'detail': 'Doctor not found.'}, status=status.HTTP_404_NOT_FOUND)
        free_start_times = list_free_start_times(doctor, requested_date)
        return Response(
            {
                'doctor': str(doctor.id),
                'date': str(requested_date),
                'slots': [start_time.strftime('%H:%M') for start_time in free_start_times],
            }
        )


class MyScheduleView(APIView):
    permission_classes = [IsDoctor]

    def get(self, request):
        doctor = request.user.doctor_profile
        weekly_schedules = doctor.schedules.order_by('day_of_week', 'start_time')
        upcoming_time_off = doctor.time_off.filter(date__gte=timezone.localdate()).order_by('date')
        return Response(
            {
                'schedules': DoctorScheduleSerializer(weekly_schedules, many=True).data,
                'time_off': DoctorTimeOffSerializer(upcoming_time_off, many=True).data,
            }
        )
