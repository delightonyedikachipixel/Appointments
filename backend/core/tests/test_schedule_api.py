from datetime import timedelta

from django.utils import timezone

from core.models import AppointmentStatus, DoctorSchedule, DoctorTimeOff

from .helpers import HabsApiTestCase, create_appointment, create_doctor, create_schedule, future_date


class ScheduleTests(HabsApiTestCase):
    def setUp(self):
        super().setUp()
        self.authenticate(self.hospital_admin)
        self.free_weekday = (self.booking_date + timedelta(days=1)).weekday()

    def create_schedule_request(self, **overrides):
        payload = {
            'doctor': str(self.doctor.id),
            'day_of_week': self.free_weekday,
            'start_time': '13:00',
            'end_time': '16:00',
            'slot_minutes': 30,
            **overrides,
        }
        return self.client.post('/api/schedules/', payload, format='json')

    def test_schedule_is_created(self):
        self.assertEqual(self.create_schedule_request().status_code, 201)

    def test_end_must_be_after_start(self):
        self.assertEqual(self.create_schedule_request(start_time='16:00', end_time='13:00').status_code, 400)

    def test_day_of_week_must_be_valid(self):
        self.assertEqual(self.create_schedule_request(day_of_week=7).status_code, 400)

    def test_slot_length_must_be_reasonable(self):
        self.assertEqual(self.create_schedule_request(slot_minutes=1).status_code, 400)
        self.assertEqual(self.create_schedule_request(slot_minutes=500).status_code, 400)

    def test_overlapping_schedule_is_rejected(self):
        self.create_schedule_request()
        self.assertEqual(self.create_schedule_request(start_time='15:00', end_time='17:00').status_code, 400)

    def test_back_to_back_schedules_are_allowed(self):
        self.create_schedule_request()
        self.assertEqual(self.create_schedule_request(start_time='16:00', end_time='18:00').status_code, 201)

    def test_doctor_of_another_hospital_is_rejected(self):
        foreign_doctor = create_doctor(self.other_hospital, 'foreign.doctor@abujacare.test')
        response = self.create_schedule_request(doctor=str(foreign_doctor.id))
        self.assertEqual(response.status_code, 400)

    def test_schedule_can_be_edited_without_clashing_with_itself(self):
        schedule = DoctorSchedule.objects.filter(doctor=self.doctor).first()
        response = self.client.patch(f'/api/schedules/{schedule.id}/', {'end_time': '11:00'}, format='json')
        self.assertEqual(response.status_code, 200)

    def test_schedule_can_be_deleted(self):
        schedule = DoctorSchedule.objects.filter(doctor=self.doctor).first()
        self.assertEqual(self.client.delete(f'/api/schedules/{schedule.id}/').status_code, 204)

    def test_schedules_of_other_hospitals_are_hidden(self):
        self.authenticate(self.other_hospital_admin)
        self.assertEqual(self.client.get('/api/schedules/').json()['count'], 0)


class TimeOffTests(HabsApiTestCase):
    def setUp(self):
        super().setUp()
        self.authenticate(self.hospital_admin)

    def request_time_off(self, doctor=None, day=None):
        return self.client.post(
            '/api/time-off/',
            {'doctor': str((doctor or self.doctor).id), 'date': str(day or self.booking_date), 'reason': 'Leave'},
            format='json',
        )

    def test_time_off_cancels_booked_appointments_and_notifies_patients(self):
        appointment = create_appointment(self.doctor, self.patient, self.booking_date)
        with self.capture_sms() as sms_sender, self.captureOnCommitCallbacks(execute=True):
            response = self.request_time_off()
        self.assertEqual(response.status_code, 201)
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, AppointmentStatus.CANCELLED)
        self.assertEqual(sms_sender.call_args.args[0], self.patient.user.phone)

    def test_time_off_removes_the_day_from_available_slots(self):
        self.request_time_off()
        response = self.client.get(f'/api/slots/?doctor={self.doctor.id}&date={self.booking_date}')
        self.assertEqual(response.json()['slots'], [])

    def test_same_day_cannot_be_marked_twice(self):
        self.request_time_off()
        self.assertEqual(self.request_time_off().status_code, 400)

    def test_past_dates_are_rejected(self):
        self.assertEqual(self.request_time_off(day=timezone.localdate() - timedelta(days=1)).status_code, 400)

    def test_foreign_doctor_is_rejected(self):
        foreign_doctor = create_doctor(self.other_hospital, 'foreign.doctor@abujacare.test')
        self.assertEqual(self.request_time_off(doctor=foreign_doctor).status_code, 400)

    def test_time_off_can_be_removed(self):
        self.request_time_off()
        time_off = DoctorTimeOff.objects.get()
        self.assertEqual(self.client.delete(f'/api/time-off/{time_off.id}/').status_code, 204)


class SlotsEndpointTests(HabsApiTestCase):
    def test_free_slots_are_listed_and_booked_ones_removed(self):
        create_appointment(self.doctor, self.patient, self.booking_date)
        self.authenticate(self.patient.user)
        response = self.client.get(f'/api/slots/?doctor={self.doctor.id}&date={self.booking_date}')
        self.assertEqual(response.json()['slots'], ['09:30', '10:00', '10:30', '11:00', '11:30'])

    def test_requires_authentication(self):
        response = self.client.get(f'/api/slots/?doctor={self.doctor.id}&date={self.booking_date}')
        self.assertEqual(response.status_code, 401)

    def test_bad_date_is_rejected(self):
        self.authenticate(self.patient.user)
        self.assertEqual(self.client.get(f'/api/slots/?doctor={self.doctor.id}&date=tomorrow').status_code, 400)

    def test_unknown_or_malformed_doctor_is_not_found(self):
        self.authenticate(self.patient.user)
        unknown = self.client.get(f'/api/slots/?doctor=00000000-0000-0000-0000-000000000000&date={self.booking_date}')
        malformed = self.client.get(f'/api/slots/?doctor=abc&date={self.booking_date}')
        self.assertEqual((unknown.status_code, malformed.status_code), (404, 404))

    def test_doctor_of_suspended_hospital_is_not_found(self):
        self.hospital.suspend()
        self.authenticate(self.patient.user)
        response = self.client.get(f'/api/slots/?doctor={self.doctor.id}&date={self.booking_date}')
        self.assertEqual(response.status_code, 404)


class MyScheduleTests(HabsApiTestCase):
    def test_doctor_sees_own_schedule_and_upcoming_time_off(self):
        DoctorTimeOff.objects.create(doctor=self.doctor, date=future_date(10), reason='Conference')
        DoctorTimeOff.objects.create(doctor=self.doctor, date=timezone.localdate() - timedelta(days=5))
        self.authenticate(self.doctor.user)
        body = self.client.get('/api/my/schedule/').json()
        self.assertEqual(len(body['schedules']), 1)
        self.assertEqual([item['reason'] for item in body['time_off']], ['Conference'])

    def test_doctor_does_not_see_colleagues_schedules(self):
        colleague = create_doctor(self.hospital, 'colleague@lagosgeneral.test', self.department, 'Dr Colleague')
        create_schedule(colleague, self.booking_date.weekday())
        self.authenticate(self.doctor.user)
        self.assertEqual(len(self.client.get('/api/my/schedule/').json()['schedules']), 1)

    def test_only_doctors_may_use_the_endpoint(self):
        self.authenticate(self.patient.user)
        self.assertEqual(self.client.get('/api/my/schedule/').status_code, 403)
