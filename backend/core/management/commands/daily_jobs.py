from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from core.models import Appointment, AppointmentStatus
from core.notifications import deliver_appointment_reminder


class Command(BaseCommand):
    help = "Send tomorrow's appointment reminders and mark missed appointments as no-shows."

    def add_arguments(self, parser):
        parser.add_argument('--window-start-hour', type=int, default=16)
        parser.add_argument('--window-end-hour', type=int, default=20)
        parser.add_argument('--ignore-window', action='store_true')

    def handle(self, *args, **options):
        reminders_sent = 0
        if options['ignore_window'] or self.is_inside_reminder_window(
            options['window_start_hour'], options['window_end_hour']
        ):
            reminders_sent = self.send_reminders()
        marked_no_show = Appointment.objects.filter(
            status=AppointmentStatus.BOOKED, date__lt=timezone.localdate()
        ).update(status=AppointmentStatus.NO_SHOW)
        self.stdout.write(f'Reminders sent: {reminders_sent}. Marked no-show: {marked_no_show}.')

    @staticmethod
    def is_inside_reminder_window(start_hour, end_hour):
        return start_hour <= timezone.localtime().hour <= end_hour

    @staticmethod
    def send_reminders():
        tomorrow = timezone.localdate() + timedelta(days=1)
        pending_reminders = Appointment.objects.filter(
            status=AppointmentStatus.BOOKED, date=tomorrow, reminder_sent=False
        ).select_related('patient__user', 'doctor__user', 'hospital')
        reminders_sent = 0
        for appointment in pending_reminders:
            if deliver_appointment_reminder(appointment):
                appointment.reminder_sent = True
                appointment.save(update_fields=['reminder_sent'])
                reminders_sent += 1
        return reminders_sent
