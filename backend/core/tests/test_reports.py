from datetime import timedelta

from django.utils import timezone

from core.models import AppointmentStatus, BookingSource

from .helpers import HabsApiTestCase, create_appointment, create_doctor, create_patient, create_schedule
from datetime import time


class ReportTests(HabsApiTestCase):
    def setUp(self):
        super().setUp()
        today = timezone.localdate()
        self.report_day = today - timedelta(days=2)
        create_appointment(self.doctor, self.patient, self.report_day, status=AppointmentStatus.COMPLETED)
        create_appointment(
            self.doctor, self.other_patient, self.report_day, start_time=time(9, 30),
            status=AppointmentStatus.NO_SHOW, source=BookingSource.WALK_IN,
        )
        create_appointment(
            self.doctor, self.patient, self.report_day, start_time=time(10, 0), status=AppointmentStatus.CANCELLED
        )
        foreign_doctor = create_doctor(self.other_hospital, 'foreign.doctor@abujacare.test')
        create_appointment(foreign_doctor, create_patient('third@example.test', 'Third', '08000000001'), self.report_day)
        self.authenticate(self.hospital_admin)

    def test_summary_counts_only_this_hospital(self):
        body = self.client.get('/api/reports/appointments/').json()
        self.assertEqual(body['total_appointments'], 3)
        self.assertEqual(body['by_status']['COMPLETED'], 1)
        self.assertEqual(body['by_status']['NO_SHOW'], 1)
        self.assertEqual(body['by_status']['CANCELLED'], 1)
        self.assertEqual(body['by_status']['BOOKED'], 0)

    def test_summary_breakdowns(self):
        body = self.client.get('/api/reports/appointments/').json()
        self.assertEqual(body['by_source']['WALK_IN'], 1)
        self.assertEqual(body['by_source']['ONLINE'], 2)
        self.assertEqual(body['by_doctor'], [
            {'doctor_id': str(self.doctor.id), 'doctor_name': 'Dr Tunde Adeyemi', 'total': 3}
        ])
        self.assertEqual(body['by_day'], [{'date': str(self.report_day), 'total': 3}])
        self.assertEqual(body['no_show_rate'], round(1 / 3, 4))

    def test_period_filter(self):
        future_start = timezone.localdate() - timedelta(days=1)
        body = self.client.get(f'/api/reports/appointments/?start_date={future_start}').json()
        self.assertEqual(body['total_appointments'], 0)
        self.assertEqual(body['no_show_rate'], 0)

    def test_invalid_periods_are_rejected(self):
        self.assertEqual(self.client.get('/api/reports/appointments/?start_date=2030-01-02&end_date=2030-01-01').status_code, 400)
        self.assertEqual(self.client.get('/api/reports/appointments/?start_date=2020-01-01&end_date=2026-01-01').status_code, 400)
        self.assertEqual(self.client.get('/api/reports/appointments/?start_date=nonsense').status_code, 400)

    def test_other_roles_are_forbidden(self):
        for user in (self.receptionist, self.doctor.user, self.patient.user, self.super_admin):
            self.authenticate(user)
            self.assertEqual(self.client.get('/api/reports/appointments/').status_code, 403)
