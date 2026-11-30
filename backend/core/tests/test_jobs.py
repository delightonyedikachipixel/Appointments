from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.utils import timezone

from core.models import Appointment, AppointmentStatus

from .helpers import HabsApiTestCase, create_appointment, create_schedule


class DailyJobsTests(HabsApiTestCase):
    def run_daily_jobs(self, *arguments, sms_delivered=True, email_delivered=True):
        output = StringIO()
        with patch('core.notifications.send_sms', return_value=sms_delivered) as sms_sender, patch(
            'core.notifications.send_email', return_value=email_delivered
        ) as email_sender:
            call_command('daily_jobs', *arguments, stdout=output)
        self.last_email_sender = email_sender
        return sms_sender, output.getvalue()

    def create_tomorrows_appointment(self):
        tomorrow = timezone.localdate() + timedelta(days=1)
        return create_appointment(self.doctor, self.patient, tomorrow)

    def test_reminders_are_sent_once_for_tomorrows_bookings(self):
        appointment = self.create_tomorrows_appointment()
        first_run_sender, first_output = self.run_daily_jobs('--ignore-window')
        second_run_sender, _ = self.run_daily_jobs('--ignore-window')
        self.assertEqual(first_run_sender.call_count, 1)
        self.assertIn('Reminders sent: 1', first_output)
        self.assertEqual(second_run_sender.call_count, 0)
        appointment.refresh_from_db()
        self.assertTrue(appointment.reminder_sent)

    def test_reminder_text_names_the_doctor_and_time(self):
        self.create_tomorrows_appointment()
        sms_sender, _ = self.run_daily_jobs('--ignore-window')
        phone_number, message_text = sms_sender.call_args.args
        self.assertEqual(phone_number, self.patient.user.phone)
        self.assertIn('Dr Tunde Adeyemi', message_text)
        self.assertIn('09:00', message_text)

    def test_reminders_wait_for_the_sending_window(self):
        self.create_tomorrows_appointment()
        current_hour = timezone.localtime().hour
        outside_window = ((current_hour + 3) % 24, (current_hour + 3) % 24)
        sms_sender, _ = self.run_daily_jobs(
            f'--window-start-hour={outside_window[0]}', f'--window-end-hour={outside_window[1]}'
        )
        self.assertEqual(sms_sender.call_count, 0)

    def test_reminders_are_sent_inside_the_window(self):
        self.create_tomorrows_appointment()
        sms_sender, _ = self.run_daily_jobs('--window-start-hour=0', '--window-end-hour=23')
        self.assertEqual(sms_sender.call_count, 1)

    def test_cancelled_and_distant_bookings_get_no_reminder(self):
        tomorrow = timezone.localdate() + timedelta(days=1)
        create_appointment(self.doctor, self.patient, tomorrow, status=AppointmentStatus.CANCELLED)
        create_appointment(self.doctor, self.other_patient, self.booking_date)
        sms_sender, _ = self.run_daily_jobs('--ignore-window')
        self.assertEqual(sms_sender.call_count, 0)

    def test_reminder_is_retried_when_both_channels_fail(self):
        appointment = self.create_tomorrows_appointment()
        self.run_daily_jobs('--ignore-window', sms_delivered=False, email_delivered=False)
        appointment.refresh_from_db()
        self.assertFalse(appointment.reminder_sent)

    def test_reminder_counts_as_sent_when_only_the_email_arrives(self):
        appointment = self.create_tomorrows_appointment()
        self.run_daily_jobs('--ignore-window', sms_delivered=False, email_delivered=True)
        appointment.refresh_from_db()
        self.assertTrue(appointment.reminder_sent)

    def test_reminder_is_also_emailed_to_the_patient(self):
        self.create_tomorrows_appointment()
        self.run_daily_jobs('--ignore-window')
        recipient_email, subject, text_body, html_body = self.last_email_sender.call_args.args
        self.assertEqual(recipient_email, self.patient.user.email)
        self.assertIn('Appointment reminder', subject)
        self.assertIn('Dr Tunde Adeyemi', text_body)
        self.assertIn('Lagos General', html_body)

    def test_missed_appointments_become_no_shows(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        missed = create_appointment(self.doctor, self.patient, yesterday)
        _, output = self.run_daily_jobs()
        missed.refresh_from_db()
        self.assertEqual(missed.status, AppointmentStatus.NO_SHOW)
        self.assertIn('Marked no-show: 1', output)

    def test_finished_visits_are_not_touched(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        completed = create_appointment(self.doctor, self.patient, yesterday, status=AppointmentStatus.COMPLETED)
        self.run_daily_jobs()
        completed.refresh_from_db()
        self.assertEqual(completed.status, AppointmentStatus.COMPLETED)
        self.assertEqual(Appointment.objects.filter(status=AppointmentStatus.NO_SHOW).count(), 0)
