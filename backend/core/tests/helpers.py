from datetime import time, timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APITestCase

from core.models import (
    Appointment,
    Department,
    Doctor,
    DoctorSchedule,
    Hospital,
    Patient,
    User,
    UserRole,
)

DEFAULT_PASSWORD = 'Str0ng-Passw0rd!'
SLOT_MINUTES = 30
SCHEDULE_START = time(9, 0)
SCHEDULE_END = time(12, 0)


def create_hospital(name='Lagos General', email='info@lagosgeneral.test', approved=True):
    hospital = Hospital.objects.create(name=name, address='Yaba, Lagos', phone='08012345678', email=email)
    if approved:
        hospital.approve()
    return hospital


def create_user(email, role, hospital=None, full_name='Test User', phone='', password=DEFAULT_PASSWORD):
    return User.objects.create_user(
        email=email, password=password, full_name=full_name, role=role, hospital=hospital, phone=phone
    )


def create_department(hospital, name='Pediatrics'):
    return Department.objects.create(name=name, hospital=hospital)


def create_doctor(hospital, email='doctor@lagosgeneral.test', department=None, full_name='Dr Tunde Adeyemi'):
    doctor_user = create_user(email, UserRole.DOCTOR, hospital, full_name)
    return Doctor.objects.create(
        user=doctor_user,
        department=department or create_department(hospital),
        specialization='Pediatrics',
        license_number='MDCN-12345',
    )


def create_patient(email='patient@example.test', full_name='Amaka Obi', phone='08011112222'):
    patient_user = create_user(email, UserRole.PATIENT, full_name=full_name, phone=phone)
    return Patient.objects.create(user=patient_user)


def create_schedule(doctor, day_of_week, start_time=SCHEDULE_START, end_time=SCHEDULE_END):
    return DoctorSchedule.objects.create(
        doctor=doctor,
        day_of_week=day_of_week,
        start_time=start_time,
        end_time=end_time,
        slot_minutes=SLOT_MINUTES,
    )


def create_appointment(doctor, patient, appointment_date, start_time=SCHEDULE_START, **extra_fields):
    start_datetime = timezone.datetime.combine(appointment_date, start_time)
    end_time = (start_datetime + timedelta(minutes=SLOT_MINUTES)).time()
    return Appointment.objects.create(
        hospital=doctor.department.hospital,
        doctor=doctor,
        patient=patient,
        date=appointment_date,
        start_time=start_time,
        end_time=end_time,
        **extra_fields,
    )


def future_date(days_ahead=3):
    return timezone.localdate() + timedelta(days=days_ahead)


class HabsApiTestCase(APITestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        email_patcher = patch('core.notifications.send_email_in_background')
        self.email_sender = email_patcher.start()
        self.addCleanup(email_patcher.stop)
        sms_patcher = patch('core.notifications.send_sms_in_background')
        self.background_sms_sender = sms_patcher.start()
        self.addCleanup(sms_patcher.stop)
        self.hospital = create_hospital()
        self.other_hospital = create_hospital('Abuja Care', 'info@abujacare.test')
        self.super_admin = create_user('super@habs.test', UserRole.SUPER_ADMIN)
        self.hospital_admin = create_user('admin@lagosgeneral.test', UserRole.HOSPITAL_ADMIN, self.hospital)
        self.other_hospital_admin = create_user('admin@abujacare.test', UserRole.HOSPITAL_ADMIN, self.other_hospital)
        self.receptionist = create_user('desk@lagosgeneral.test', UserRole.RECEPTIONIST, self.hospital)
        self.department = create_department(self.hospital)
        self.doctor = create_doctor(self.hospital, department=self.department)
        self.patient = create_patient()
        self.other_patient = create_patient('second@example.test', 'Chidi Eze', '08033334444')
        self.booking_date = future_date()
        create_schedule(self.doctor, self.booking_date.weekday())

    def authenticate(self, user):
        self.client.force_authenticate(user=user)

    def book_as(self, user, start_time='09:00', doctor=None, booking_date=None, **extra_payload):
        self.authenticate(user)
        payload = {
            'doctor': str((doctor or self.doctor).id),
            'date': str(booking_date or self.booking_date),
            'start_time': start_time,
            **extra_payload,
        }
        return self.client.post('/api/appointments/', payload, format='json')

    def capture_sms(self):
        return patch('core.notifications.send_sms_in_background')

    @staticmethod
    def results_of(response):
        return response.json()['results']
