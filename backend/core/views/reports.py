from django.db.models import Count
from rest_framework.response import Response
from rest_framework.views import APIView

from ..models import Appointment, AppointmentStatus, BookingSource
from ..permissions import IsHospitalAdmin
from ..serializers import ReportPeriodSerializer


class AppointmentReportView(APIView):
    permission_classes = [IsHospitalAdmin]

    def get(self, request):
        period_serializer = ReportPeriodSerializer(data=request.query_params)
        period_serializer.is_valid(raise_exception=True)
        start_date = period_serializer.validated_data['start_date']
        end_date = period_serializer.validated_data['end_date']
        appointments = Appointment.objects.filter(
            hospital=request.user.hospital, date__range=(start_date, end_date)
        )
        total_appointments = appointments.count()
        counts_by_status = self.count_by_field(appointments, 'status', AppointmentStatus.values)
        counts_by_source = self.count_by_field(appointments, 'source', BookingSource.values)
        no_show_rate = counts_by_status[AppointmentStatus.NO_SHOW] / total_appointments if total_appointments else 0
        counts_by_doctor = [
            {
                'doctor_id': row['doctor_id'],
                'doctor_name': row['doctor__user__full_name'],
                'total': row['total'],
            }
            for row in appointments.values('doctor_id', 'doctor__user__full_name')
            .annotate(total=Count('id'))
            .order_by('-total', 'doctor__user__full_name')
        ]
        counts_by_day = [
            {'date': row['date'], 'total': row['total']}
            for row in appointments.values('date').annotate(total=Count('id')).order_by('date')
        ]
        return Response(
            {
                'start_date': start_date,
                'end_date': end_date,
                'total_appointments': total_appointments,
                'no_show_rate': round(no_show_rate, 4),
                'by_status': counts_by_status,
                'by_source': counts_by_source,
                'by_doctor': counts_by_doctor,
                'by_day': counts_by_day,
            }
        )

    @staticmethod
    def count_by_field(appointments, field_name, all_values):
        counts = {value: 0 for value in all_values}
        for row in appointments.values(field_name).annotate(total=Count('id')):
            counts[row[field_name]] = row['total']
        return counts
