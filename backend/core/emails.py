import logging
import threading
from datetime import datetime, timezone as datetime_timezone

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.utils import timezone

logger = logging.getLogger(__name__)

CALENDAR_LINE_BREAK = '\r\n'


def send_email(recipient_email, subject, text_body, html_body=None, attachments=None):
    if not recipient_email:
        return False
    message = EmailMultiAlternatives(
        subject=subject,
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[recipient_email],
    )
    if html_body:
        message.attach_alternative(html_body, 'text/html')
    for filename, content, mime_type in attachments or []:
        message.attach(filename, content, mime_type)
    try:
        message.send()
    except Exception:
        logger.exception('Email to %s failed', recipient_email)
        return False
    return True


def send_email_in_background(recipient_email, subject, text_body, html_body=None, attachments=None):
    threading.Thread(
        target=send_email,
        args=(recipient_email, subject, text_body, html_body, attachments),
        daemon=True,
    ).start()


def escape_calendar_text(raw_text):
    return (
        raw_text.replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,').replace('\n', '\\n')
    )


def format_calendar_moment(moment):
    return moment.astimezone(datetime_timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def build_calendar_invite(appointment):
    start_moment = timezone.make_aware(datetime.combine(appointment.date, appointment.start_time))
    end_moment = timezone.make_aware(datetime.combine(appointment.date, appointment.end_time))
    summary = f'Appointment with {appointment.doctor.user.full_name}'
    location = f'{appointment.hospital.name}, {appointment.hospital.address}'
    calendar_lines = [
        'BEGIN:VCALENDAR',
        'VERSION:2.0',
        'PRODID:-//HABS//Appointments//EN',
        'METHOD:PUBLISH',
        'BEGIN:VEVENT',
        f'UID:{appointment.id}@habs',
        f'DTSTAMP:{format_calendar_moment(timezone.now())}',
        f'DTSTART:{format_calendar_moment(start_moment)}',
        f'DTEND:{format_calendar_moment(end_moment)}',
        f'SUMMARY:{escape_calendar_text(summary)}',
        f'LOCATION:{escape_calendar_text(location)}',
        'END:VEVENT',
        'END:VCALENDAR',
    ]
    return CALENDAR_LINE_BREAK.join(calendar_lines) + CALENDAR_LINE_BREAK
