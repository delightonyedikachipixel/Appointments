from datetime import time, timedelta

from django.utils import timezone

from core.models import Appointment, AppointmentStatus, AuditLog, BookingSource, UserRole

from .helpers import (
    HabsApiTestCase,
    create_appointment,
    create_doctor,
    create_schedule,
    create_user,
)


class BookingTests(HabsApiTestCase):
    def test_patient_books_an_online_appointment(self):
        response = self.book_as(self.patient.user)
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body['status'], AppointmentStatus.BOOKED)
        self.assertEqual(body['source'], BookingSource.ONLINE)
        self.assertEqual(body['end_time'], '09:30:00')
        self.assertEqual(body['patient'], str(self.patient.id))
        self.assertTrue(AuditLog.objects.filter(action='BOOKED_APPOINTMENT').exists())

    def test_booking_sends_a_confirmation_sms(self):
        with self.capture_sms() as sms_sender, self.captureOnCommitCallbacks(execute=True):
            self.book_as(self.patient.user)
        phone_number, message_text = sms_sender.call_args.args
        self.assertEqual(phone_number, self.patient.user.phone)
        self.assertTrue(message_text.startswith('Booked: Dr Tunde Adeyemi at Lagos General'))

    def test_patient_account_without_a_profile_cannot_book(self):
        profileless_patient = create_user('noprofile@example.test', UserRole.PATIENT)
        response = self.book_as(profileless_patient)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Appointment.objects.count(), 0)

    def test_same_slot_cannot_be_booked_twice(self):
        self.assertEqual(self.book_as(self.patient.user).status_code, 201)
        second_attempt = self.book_as(self.other_patient.user)
        self.assertEqual(second_attempt.status_code, 400)
        self.assertEqual(Appointment.objects.count(), 1)

    def test_cancelled_slot_can_be_booked_again(self):
        first_booking = self.book_as(self.patient.user).json()
        self.client.post(f"/api/appointments/{first_booking['id']}/cancel/")
        self.assertEqual(self.book_as(self.other_patient.user).status_code, 201)

    def test_time_outside_the_schedule_is_rejected(self):
        self.assertEqual(self.book_as(self.patient.user, start_time='15:00').status_code, 400)
        self.assertEqual(self.book_as(self.patient.user, start_time='09:10').status_code, 400)

    def test_past_slot_is_rejected(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        create_schedule(self.doctor, yesterday.weekday(), time(0, 0), time(23, 30))
        response = self.book_as(self.patient.user, booking_date=yesterday)
        self.assertEqual(response.status_code, 400)

    def test_doctor_of_suspended_hospital_cannot_be_booked(self):
        self.hospital.suspend()
        self.assertEqual(self.book_as(self.patient.user).status_code, 404)

    def test_deactivated_doctor_cannot_be_booked(self):
        self.doctor.user.is_active = False
        self.doctor.user.save()
        self.assertEqual(self.book_as(self.patient.user).status_code, 404)

    def test_malformed_payload_is_rejected(self):
        self.authenticate(self.patient.user)
        response = self.client.post('/api/appointments/', {'doctor': 'nope'}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_unauthenticated_and_doctor_bookings_are_rejected(self):
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.post('/api/appointments/', {}, format='json').status_code, 401)
        self.assertEqual(self.book_as(self.doctor.user).status_code, 403)
        self.assertEqual(self.book_as(self.super_admin).status_code, 403)


class FrontDeskBookingTests(HabsApiTestCase):
    def test_receptionist_books_a_walk_in_for_a_patient(self):
        response = self.book_as(self.receptionist, patient=str(self.patient.id))
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['source'], BookingSource.WALK_IN)

    def test_receptionist_can_record_a_phone_booking(self):
        response = self.book_as(self.receptionist, patient=str(self.patient.id), source='PHONE')
        self.assertEqual(response.json()['source'], BookingSource.PHONE)

    def test_receptionist_cannot_claim_online_as_source(self):
        response = self.book_as(self.receptionist, patient=str(self.patient.id), source='ONLINE')
        self.assertEqual(response.status_code, 400)

    def test_patient_is_required_for_front_desk_bookings(self):
        self.assertEqual(self.book_as(self.receptionist).status_code, 400)

    def test_front_desk_cannot_book_doctors_of_another_hospital(self):
        foreign_doctor = create_doctor(self.other_hospital, 'foreign.doctor@abujacare.test')
        create_schedule(foreign_doctor, self.booking_date.weekday())
        response = self.book_as(self.receptionist, doctor=foreign_doctor, patient=str(self.patient.id))
        self.assertEqual(response.status_code, 404)

    def test_hospital_admin_can_also_book_for_patients(self):
        self.assertEqual(self.book_as(self.hospital_admin, patient=str(self.patient.id)).status_code, 201)


class AppointmentVisibilityTests(HabsApiTestCase):
    def setUp(self):
        super().setUp()
        self.patient_appointment = create_appointment(self.doctor, self.patient, self.booking_date)
        self.other_appointment = create_appointment(
            self.doctor, self.other_patient, self.booking_date, start_time=time(9, 30)
        )

    def listed_ids(self, user, query=''):
        self.authenticate(user)
        return {item['id'] for item in self.results_of(self.client.get(f'/api/appointments/{query}'))}

    def test_patient_sees_only_own_appointments(self):
        self.assertEqual(self.listed_ids(self.patient.user), {str(self.patient_appointment.id)})

    def test_doctor_sees_own_appointments(self):
        self.assertEqual(len(self.listed_ids(self.doctor.user)), 2)
        colleague = create_doctor(self.hospital, 'colleague@lagosgeneral.test', self.department, 'Dr Colleague')
        self.assertEqual(self.listed_ids(colleague.user), set())

    def test_front_desk_sees_the_whole_hospital_only(self):
        self.assertEqual(len(self.listed_ids(self.receptionist)), 2)
        self.assertEqual(self.listed_ids(self.other_hospital_admin), set())

    def test_super_admin_sees_no_patient_bookings(self):
        self.assertEqual(self.listed_ids(self.super_admin), set())

    def test_filters(self):
        self.assertEqual(len(self.listed_ids(self.receptionist, f'?date={self.booking_date}')), 2)
        self.assertEqual(self.listed_ids(self.receptionist, f'?date={self.booking_date + timedelta(days=1)}'), set())
        self.assertEqual(self.listed_ids(self.receptionist, '?status=cancelled'), set())
        self.assertEqual(len(self.listed_ids(self.receptionist, f'?doctor={self.doctor.id}')), 2)

    def test_malformed_filters_return_nothing_instead_of_failing(self):
        self.assertEqual(self.listed_ids(self.receptionist, '?date=garbage'), set())
        self.assertEqual(self.listed_ids(self.receptionist, '?doctor=garbage'), set())

    def test_foreign_appointment_is_not_reachable(self):
        self.authenticate(self.patient.user)
        response = self.client.get(f'/api/appointments/{self.other_appointment.id}/')
        self.assertEqual(response.status_code, 404)
        response = self.client.post(f'/api/appointments/{self.other_appointment.id}/cancel/')
        self.assertEqual(response.status_code, 404)

    def test_other_hospitals_staff_cannot_check_in(self):
        self.authenticate(self.other_hospital_admin)
        response = self.client.post(f'/api/appointments/{self.patient_appointment.id}/check-in/')
        self.assertEqual(response.status_code, 404)


class AppointmentLifecycleTests(HabsApiTestCase):
    def setUp(self):
        super().setUp()
        self.appointment = create_appointment(self.doctor, self.patient, self.booking_date)

    def post_action(self, user, action, payload=None):
        self.authenticate(user)
        return self.client.post(f'/api/appointments/{self.appointment.id}/{action}/', payload or {}, format='json')

    def test_patient_cancels_and_is_notified(self):
        with self.capture_sms() as sms_sender, self.captureOnCommitCallbacks(execute=True):
            response = self.post_action(self.patient.user, 'cancel')
        self.assertEqual(response.json()['status'], AppointmentStatus.CANCELLED)
        self.assertTrue(sms_sender.call_args.args[1].startswith('Cancelled:'))

    def test_cancelled_appointments_cannot_be_cancelled_again(self):
        self.post_action(self.patient.user, 'cancel')
        self.assertEqual(self.post_action(self.patient.user, 'cancel').status_code, 400)

    def test_patient_reschedules_and_is_notified(self):
        with self.capture_sms() as sms_sender, self.captureOnCommitCallbacks(execute=True):
            response = self.post_action(
                self.patient.user, 'reschedule', {'date': str(self.booking_date), 'start_time': '10:00'}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['start_time'], '10:00:00')
        self.assertEqual(response.json()['end_time'], '10:30:00')
        self.assertTrue(sms_sender.call_args.args[1].startswith('Rescheduled:'))

    def test_reschedule_to_a_taken_slot_is_rejected(self):
        create_appointment(self.doctor, self.other_patient, self.booking_date, start_time=time(10, 0))
        response = self.post_action(
            self.patient.user, 'reschedule', {'date': str(self.booking_date), 'start_time': '10:00'}
        )
        self.assertEqual(response.status_code, 400)

    def test_reschedule_resets_the_reminder_flag(self):
        Appointment.objects.filter(pk=self.appointment.pk).update(reminder_sent=True)
        self.post_action(self.patient.user, 'reschedule', {'date': str(self.booking_date), 'start_time': '11:00'})
        self.appointment.refresh_from_db()
        self.assertFalse(self.appointment.reminder_sent)

    def test_reschedule_to_a_time_in_the_past_is_rejected(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        response = self.post_action(
            self.patient.user, 'reschedule', {'date': str(yesterday), 'start_time': '09:00'}
        )
        self.assertEqual(response.status_code, 400)

    def test_check_in_is_front_desk_only(self):
        self.assertEqual(self.post_action(self.patient.user, 'check-in').status_code, 403)
        self.assertEqual(self.post_action(self.doctor.user, 'check-in').status_code, 403)
        self.assertEqual(self.post_action(self.receptionist, 'check-in').json()['status'], AppointmentStatus.CHECKED_IN)

    def test_complete_requires_check_in_and_the_doctor(self):
        self.assertEqual(self.post_action(self.doctor.user, 'complete').status_code, 400)
        self.post_action(self.receptionist, 'check-in')
        self.assertEqual(self.post_action(self.receptionist, 'complete').status_code, 403)
        completed = self.post_action(self.doctor.user, 'complete')
        self.assertEqual(completed.json()['status'], AppointmentStatus.COMPLETED)

    def test_colleague_doctor_cannot_complete_the_visit(self):
        self.post_action(self.receptionist, 'check-in')
        colleague = create_doctor(self.hospital, 'colleague@lagosgeneral.test', self.department, 'Dr Colleague')
        self.assertEqual(self.post_action(colleague.user, 'complete').status_code, 404)

    def test_checked_in_appointments_cannot_be_cancelled(self):
        self.post_action(self.receptionist, 'check-in')
        self.assertEqual(self.post_action(self.patient.user, 'cancel').status_code, 400)

    def test_no_show_is_rejected_before_the_slot_time(self):
        self.assertEqual(self.post_action(self.receptionist, 'no-show').status_code, 400)

    def test_no_show_after_the_slot_time(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        Appointment.objects.filter(pk=self.appointment.pk).update(date=yesterday)
        response = self.post_action(self.receptionist, 'no-show')
        self.assertEqual(response.json()['status'], AppointmentStatus.NO_SHOW)

    def test_patients_cannot_mark_no_show(self):
        self.assertEqual(self.post_action(self.patient.user, 'no-show').status_code, 403)

    def test_every_transition_is_audited(self):
        self.post_action(self.receptionist, 'check-in')
        self.post_action(self.doctor.user, 'complete')
        recorded_actions = set(AuditLog.objects.values_list('action', flat=True))
        self.assertTrue({'CHECKED_IN_PATIENT', 'COMPLETED_APPOINTMENT'} <= recorded_actions)
