from datetime import time, timedelta

from django.test import TestCase
from django.utils import timezone

from core.models import AppointmentStatus, DoctorTimeOff
from core.scheduling import (
    build_daily_slots,
    find_free_slot_end,
    has_slot_started,
    list_free_start_times,
)

from .helpers import (
    create_appointment,
    create_doctor,
    create_hospital,
    create_patient,
    create_schedule,
    future_date,
)


class SchedulingTests(TestCase):
    def setUp(self):
        self.hospital = create_hospital()
        self.doctor = create_doctor(self.hospital)
        self.patient = create_patient()
        self.slot_date = future_date()
        create_schedule(self.doctor, self.slot_date.weekday())

    def test_daily_slots_cover_the_schedule(self):
        slots = build_daily_slots(self.doctor, self.slot_date)
        self.assertEqual(len(slots), 6)
        self.assertEqual(slots[0], (time(9, 0), time(9, 30)))
        self.assertEqual(slots[-1], (time(11, 30), time(12, 0)))

    def test_no_slots_on_a_day_without_schedule(self):
        day_without_schedule = self.slot_date + timedelta(days=1)
        self.assertEqual(build_daily_slots(self.doctor, day_without_schedule), [])

    def test_time_off_removes_all_slots(self):
        DoctorTimeOff.objects.create(doctor=self.doctor, date=self.slot_date)
        self.assertEqual(build_daily_slots(self.doctor, self.slot_date), [])

    def test_find_free_slot_end_returns_end_time(self):
        self.assertEqual(find_free_slot_end(self.doctor, self.slot_date, time(9, 0)), time(9, 30))

    def test_find_free_slot_end_rejects_times_off_the_grid(self):
        self.assertIsNone(find_free_slot_end(self.doctor, self.slot_date, time(9, 15)))
        self.assertIsNone(find_free_slot_end(self.doctor, self.slot_date, time(15, 0)))

    def test_booked_slot_is_not_free(self):
        create_appointment(self.doctor, self.patient, self.slot_date)
        self.assertIsNone(find_free_slot_end(self.doctor, self.slot_date, time(9, 0)))

    def test_ignored_appointment_does_not_block_itself(self):
        appointment = create_appointment(self.doctor, self.patient, self.slot_date)
        free_end = find_free_slot_end(
            self.doctor, self.slot_date, time(9, 0), ignored_appointment_id=appointment.id
        )
        self.assertEqual(free_end, time(9, 30))

    def test_cancelled_appointment_frees_the_slot(self):
        create_appointment(self.doctor, self.patient, self.slot_date, status=AppointmentStatus.CANCELLED)
        self.assertEqual(find_free_slot_end(self.doctor, self.slot_date, time(9, 0)), time(9, 30))

    def test_free_start_times_exclude_booked_ones(self):
        create_appointment(self.doctor, self.patient, self.slot_date)
        free_start_times = list_free_start_times(self.doctor, self.slot_date)
        self.assertNotIn(time(9, 0), free_start_times)
        self.assertIn(time(9, 30), free_start_times)

    def test_has_slot_started(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        self.assertTrue(has_slot_started(yesterday, time(9, 0)))
        self.assertFalse(has_slot_started(future_date(), time(9, 0)))

    def test_past_slots_are_not_offered(self):
        free_start_times = list_free_start_times(self.doctor, timezone.localdate() - timedelta(days=7))
        self.assertEqual(free_start_times, [])
