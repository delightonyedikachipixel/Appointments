from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.db import transaction
from django.template.loader import render_to_string

from .emails import build_calendar_invite, send_email, send_email_in_background
from .models import AppointmentStatus
from .sms import send_sms, send_sms_in_background

EMAIL_TEXT_TEMPLATE = 'core/email/message.txt'
EMAIL_HTML_TEMPLATE = 'core/email/message.html'
CALENDAR_INVITE_FILENAME = 'appointment.ics'
CALENDAR_INVITE_MIME_TYPE = 'text/calendar'

APPOINTMENT_EMAIL_WORDING = {
    'Booked': ('Appointment booked', 'Your appointment has been booked.'),
    'Rescheduled': ('Appointment rescheduled', 'Your appointment has been moved to the time below.'),
    'Cancelled': ('Appointment cancelled', 'Your appointment has been cancelled.'),
    'Cancelled, doctor unavailable': (
        'Appointment cancelled',
        'Your appointment was cancelled because the doctor is unavailable. Please book another time.',
    ),
    'Details': ('Your appointment details', 'Here are the details of your appointment.'),
    'Reminder': ('Appointment reminder', 'This is a reminder about your appointment tomorrow.'),
}


def queue_sms(raw_phone_number, message_text):
    transaction.on_commit(lambda: send_sms_in_background(raw_phone_number, message_text))


def render_email_bodies(email_context):
    return (
        render_to_string(EMAIL_TEXT_TEMPLATE, email_context),
        render_to_string(EMAIL_HTML_TEMPLATE, email_context),
    )


def queue_email(recipient_email, subject, email_context, attachments=None):
    text_body, html_body = render_email_bodies(email_context)
    transaction.on_commit(
        lambda: send_email_in_background(recipient_email, subject, text_body, html_body, attachments)
    )


def build_password_link(user):
    token = default_token_generator.make_token(user)
    return f'{settings.FRONTEND_URL}/set-password?uid={user.pk}&token={token}'


def send_password_link(user, introduction):
    password_link = build_password_link(user)
    queue_sms(user.phone, f'{introduction} Set your password here: {password_link}')
    queue_email(
        user.email,
        'Set your HABS password',
        {
            'headline': 'Set your password',
            'recipient_name': user.full_name,
            'lines': [introduction, 'Use the button below to choose a password. The link works once and expires soon.'],
            'action_label': 'Set password',
            'action_url': password_link,
        },
    )
    return password_link


def describe_appointment(appointment):
    return (
        f'{appointment.doctor.user.full_name} at {appointment.hospital.name}, '
        f'{appointment.date:%a %d %b %Y} {appointment.start_time:%H:%M}.'
    )


def build_appointment_details(appointment):
    return [
        ('Doctor', appointment.doctor.user.full_name),
        ('Hospital', appointment.hospital.name),
        ('Address', appointment.hospital.address),
        ('Date', f'{appointment.date:%A %d %B %Y}'),
        ('Time', f'{appointment.start_time:%H:%M} to {appointment.end_time:%H:%M}'),
        ('Status', appointment.get_status_display()),
    ]


def build_appointment_email(appointment, headline):
    email_title, opening_sentence = APPOINTMENT_EMAIL_WORDING.get(headline, (headline, f'Update: {headline}.'))
    subject = f'{email_title}: {appointment.doctor.user.full_name} on {appointment.date:%d %b %Y}'
    email_context = {
        'headline': email_title,
        'recipient_name': appointment.patient.user.full_name,
        'lines': [opening_sentence],
        'details': build_appointment_details(appointment),
    }
    return subject, email_context


def email_appointment_details(appointment, headline, include_calendar_invite=False):
    subject, email_context = build_appointment_email(appointment, headline)
    attachments = None
    if include_calendar_invite:
        attachments = [(CALENDAR_INVITE_FILENAME, build_calendar_invite(appointment), CALENDAR_INVITE_MIME_TYPE)]
    queue_email(appointment.patient.user.email, subject, email_context, attachments)


def notify_patient(appointment, headline, include_calendar_invite=False):
    queue_sms(appointment.patient.user.phone, f'{headline}: {describe_appointment(appointment)}')
    email_appointment_details(appointment, headline, include_calendar_invite)


def deliver_appointment_reminder(appointment):
    patient_user = appointment.patient.user
    subject, email_context = build_appointment_email(appointment, 'Reminder')
    text_body, html_body = render_email_bodies(email_context)
    sms_delivered = send_sms(patient_user.phone, f'Reminder: {describe_appointment(appointment)}')
    email_delivered = send_email(patient_user.email, subject, text_body, html_body)
    return sms_delivered or email_delivered


def cancel_booked_appointments(appointment_queryset, headline):
    cancelled_count = 0
    booked_appointments = appointment_queryset.filter(status=AppointmentStatus.BOOKED).select_related(
        'doctor__user', 'patient__user', 'hospital'
    )
    for appointment in booked_appointments:
        appointment.status = AppointmentStatus.CANCELLED
        appointment.save(update_fields=['status'])
        notify_patient(appointment, headline)
        cancelled_count += 1
    return cancelled_count
