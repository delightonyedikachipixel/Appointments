from datetime import datetime, timedelta

from django.utils import timezone

from .models import Appointment, AppointmentStatus


def has_slot_started(slot_date, slot_start_time):
    slot_start = timezone.make_aware(datetime.combine(slot_date, slot_start_time))
    return slot_start <= timezone.now()


def build_daily_slots(doctor, slot_date):
    if doctor.time_off.filter(date=slot_date).exists():
        return []
    daily_slots = []
    for schedule in doctor.schedules.filter(day_of_week=slot_date.weekday()):
        slot_start = datetime.combine(slot_date, schedule.start_time)
        schedule_end = datetime.combine(slot_date, schedule.end_time)
        slot_length = timedelta(minutes=schedule.slot_minutes)
        while slot_start + slot_length <= schedule_end:
            daily_slots.append((slot_start.time(), (slot_start + slot_length).time()))
            slot_start += slot_length
    return daily_slots


def active_appointments_at(doctor, slot_date):
    return Appointment.objects.filter(doctor=doctor, date=slot_date).exclude(status=AppointmentStatus.CANCELLED)


def find_free_slot_end(doctor, slot_date, requested_start_time, ignored_appointment_id=None):
    for slot_start, slot_end in build_daily_slots(doctor, slot_date):
        if slot_start != requested_start_time:
            continue
        conflicting_appointments = active_appointments_at(doctor, slot_date).filter(start_time=requested_start_time)
        if ignored_appointment_id:
            conflicting_appointments = conflicting_appointments.exclude(id=ignored_appointment_id)
        return None if conflicting_appointments.exists() else slot_end
    return None


def list_free_start_times(doctor, slot_date):
    booked_start_times = set(active_appointments_at(doctor, slot_date).values_list('start_time', flat=True))
    free_start_times = {
        slot_start
        for slot_start, _ in build_daily_slots(doctor, slot_date)
        if slot_start not in booked_start_times and not has_slot_started(slot_date, slot_start)
    }
    return sorted(free_start_times)
