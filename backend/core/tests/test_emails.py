from datetime import time
from unittest.mock import patch

from django.core import mail
from django.test import TestCase
from django.utils import timezone

from core.emails import build_calendar_invite, escape_calendar_text, send_email
from core.models import AppointmentStatus

from .helpers import HabsApiTestCase, create_appointment


class SendEmailTests(TestCase):
    def test_sends_plain_and_html_versions(self):
        delivered = send_email('amaka@example.test', 'Hello', 'Plain text', '<p>Rich text</p>')
        self.assertTrue(delivered)
        sent_message = mail.outbox[0]
        self.assertEqual(sent_message.to, ['amaka@example.test'])
        self.assertEqual(sent_message.subject, 'Hello')
        self.assertEqual(sent_message.body, 'Plain text')
        self.assertEqual(sent_message.alternatives[0].content, '<p>Rich text</p>')

    def test_attaches_files(self):
        send_email('amaka@example.test', 'Invite', 'Body', attachments=[('appointment.ics', 'BEGIN', 'text/calendar')])
        attachment = mail.outbox[0].attachments[0]
        self.assertEqual(attachment.filename, 'appointment.ics')

    def test_returns_false_without_a_recipient(self):
        self.assertFalse(send_email('', 'Hello', 'Body'))
        self.assertEqual(len(mail.outbox), 0)

    def test_returns_false_when_the_mail_server_fails(self):
        with patch('core.emails.EmailMultiAlternatives.send', side_effect=OSError('connection refused')):
            self.assertFalse(send_email('amaka@example.test', 'Hello', 'Body'))


class CalendarInviteTests(HabsApiTestCase):
    def test_invite_contains_the_event_details_in_utc(self):
        appointment = create_appointment(self.doctor, self.patient, self.booking_date, time(9, 0))
        invite = build_calendar_invite(appointment)
        self.assertTrue(invite.startswith('BEGIN:VCALENDAR'))
        self.assertIn(f'UID:{appointment.id}@habs', invite)
        self.assertIn(f'DTSTART:{self.booking_date:%Y%m%d}T080000Z', invite)
        self.assertIn(f'DTEND:{self.booking_date:%Y%m%d}T083000Z', invite)
        self.assertIn('SUMMARY:Appointment with Dr Tunde Adeyemi', invite)
        self.assertIn('LOCATION:Lagos General\\, Yaba\\, Lagos', invite)
        self.assertTrue(invite.endswith('END:VCALENDAR\r\n'))

    def test_special_characters_are_escaped(self):
        self.assertEqual(escape_calendar_text('a,b;c\\d\ne'), 'a\\,b\\;c\\\\d\\ne')


class AppointmentEmailTests(HabsApiTestCase):
    def book_and_capture(self, start_time='09:00'):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.book_as(self.patient.user, start_time)
        return response

    def last_email(self):
        recipient_email, subject, text_body, html_body, attachments = self.email_sender.call_args.args
        return {
            'recipient': recipient_email,
            'subject': subject,
            'text': text_body,
            'html': html_body,
            'attachments': attachments,
        }

    def test_booking_emails_the_patient_with_a_calendar_invite(self):
        response = self.book_and_capture()
        self.assertEqual(response.status_code, 201)
        sent_email = self.last_email()
        self.assertEqual(sent_email['recipient'], 'patient@example.test')
        self.assertIn('Appointment booked', sent_email['subject'])
        self.assertIn('Dr Tunde Adeyemi', sent_email['subject'])
        self.assertIn('Lagos General', sent_email['html'])
        self.assertIn('09:00 to 09:30', sent_email['text'])
        filename, content, mime_type = sent_email['attachments'][0]
        self.assertEqual((filename, mime_type), ('appointment.ics', 'text/calendar'))
        self.assertIn('BEGIN:VEVENT', content)

    def test_failed_booking_sends_no_email(self):
        self.book_and_capture()
        self.email_sender.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            response = self.book_as(self.other_patient.user)
        self.assertEqual(response.status_code, 400)
        self.email_sender.assert_not_called()

    def test_cancelling_emails_the_patient_without_an_invite(self):
        appointment_id = self.book_and_capture().json()['id']
        self.email_sender.reset_mock()
        self.authenticate(self.patient.user)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(f'/api/appointments/{appointment_id}/cancel/')
        sent_email = self.last_email()
        self.assertIn('Appointment cancelled', sent_email['subject'])
        self.assertIsNone(sent_email['attachments'])

    def test_rescheduling_emails_the_new_time_with_an_invite(self):
        appointment_id = self.book_and_capture().json()['id']
        self.email_sender.reset_mock()
        self.authenticate(self.patient.user)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                f'/api/appointments/{appointment_id}/reschedule/',
                {'date': str(self.booking_date), 'start_time': '10:00'},
                format='json',
            )
        self.assertEqual(response.status_code, 200)
        sent_email = self.last_email()
        self.assertIn('Appointment rescheduled', sent_email['subject'])
        self.assertIn('10:00 to 10:30', sent_email['text'])
        self.assertIsNotNone(sent_email['attachments'])

    def test_front_desk_booking_emails_the_patient_not_the_receptionist(self):
        self.authenticate(self.receptionist)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                '/api/appointments/',
                {
                    'doctor': str(self.doctor.id),
                    'date': str(self.booking_date),
                    'start_time': '09:30',
                    'patient': str(self.patient.id),
                },
                format='json',
            )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.last_email()['recipient'], 'patient@example.test')

    def test_patient_can_email_themselves_the_appointment_details(self):
        appointment_id = self.book_and_capture().json()['id']
        self.email_sender.reset_mock()
        self.authenticate(self.patient.user)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(f'/api/appointments/{appointment_id}/email/')
        self.assertEqual(response.status_code, 202)
        self.assertIn('patient@example.test', response.json()['detail'])
        sent_email = self.last_email()
        self.assertIn('Your appointment details', sent_email['subject'])
        self.assertIsNotNone(sent_email['attachments'])

    def test_emailing_a_cancelled_appointment_has_no_invite(self):
        cancelled = create_appointment(
            self.doctor, self.patient, self.booking_date, status=AppointmentStatus.CANCELLED
        )
        self.authenticate(self.patient.user)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(f'/api/appointments/{cancelled.id}/email/')
        self.assertEqual(response.status_code, 202)
        self.assertIsNone(self.last_email()['attachments'])

    def test_front_desk_can_resend_details_for_their_hospital(self):
        appointment = create_appointment(self.doctor, self.patient, self.booking_date)
        self.authenticate(self.receptionist)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(f'/api/appointments/{appointment.id}/email/')
        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.last_email()['recipient'], 'patient@example.test')

    def test_another_patient_cannot_trigger_the_email(self):
        appointment = create_appointment(self.doctor, self.patient, self.booking_date)
        self.authenticate(self.other_patient.user)
        response = self.client.post(f'/api/appointments/{appointment.id}/email/')
        self.assertEqual(response.status_code, 404)
        self.email_sender.assert_not_called()

    def test_other_hospital_staff_cannot_trigger_the_email(self):
        appointment = create_appointment(self.doctor, self.patient, self.booking_date)
        self.authenticate(self.other_hospital_admin)
        response = self.client.post(f'/api/appointments/{appointment.id}/email/')
        self.assertEqual(response.status_code, 404)

    def test_doctors_cannot_trigger_the_email(self):
        appointment = create_appointment(self.doctor, self.patient, self.booking_date)
        self.authenticate(self.doctor.user)
        response = self.client.post(f'/api/appointments/{appointment.id}/email/')
        self.assertEqual(response.status_code, 403)

    def test_anonymous_users_cannot_trigger_the_email(self):
        appointment = create_appointment(self.doctor, self.patient, self.booking_date)
        response = self.client.post(f'/api/appointments/{appointment.id}/email/')
        self.assertEqual(response.status_code, 401)


class PasswordEmailTests(HabsApiTestCase):
    def test_forgot_password_emails_a_reset_link(self):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                '/api/auth/forgot-password/', {'email': 'patient@example.test'}, format='json'
            )
        self.assertEqual(response.status_code, 200)
        recipient_email, subject, text_body, html_body, _ = self.email_sender.call_args.args
        self.assertEqual(recipient_email, 'patient@example.test')
        self.assertEqual(subject, 'Set your HABS password')
        self.assertIn('/set-password?uid=', text_body)
        self.assertIn('Set password', html_body)

    def test_unknown_email_sends_nothing(self):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post('/api/auth/forgot-password/', {'email': 'nobody@example.test'}, format='json')
        self.assertEqual(response.status_code, 200)
        self.email_sender.assert_not_called()

    def test_invited_staff_receive_the_link_by_email(self):
        self.authenticate(self.hospital_admin)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                '/api/receptionists/',
                {'email': 'newdesk@lagosgeneral.test', 'full_name': 'Tolu Ade', 'phone': '08055556666'},
                format='json',
            )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.email_sender.call_args.args[0], 'newdesk@lagosgeneral.test')
