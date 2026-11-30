from django.db import IntegrityError, transaction
from django.test import TestCase

from core.models import AppointmentStatus, Hospital, HospitalStatus, User, UserRole

from .helpers import (
    create_appointment,
    create_doctor,
    create_hospital,
    create_patient,
    create_schedule,
    create_user,
    future_date,
)


class HospitalModelTests(TestCase):
    def test_new_hospital_is_pending_without_code(self):
        hospital = create_hospital(approved=False)
        self.assertEqual(hospital.status, HospitalStatus.PENDING)
        self.assertIsNone(hospital.code)

    def test_approval_generates_unique_code_and_activates(self):
        first = create_hospital('First', 'first@hospital.test')
        second = create_hospital('Second', 'second@hospital.test')
        self.assertEqual(first.status, HospitalStatus.ACTIVE)
        self.assertRegex(first.code, r'^HSP-[0-9A-F]{6}$')
        self.assertNotEqual(first.code, second.code)

    def test_approving_twice_keeps_the_same_code(self):
        hospital = create_hospital()
        original_code = hospital.code
        hospital.approve()
        self.assertEqual(hospital.code, original_code)

    def test_suspend_and_reactivate(self):
        hospital = create_hospital()
        hospital.suspend()
        self.assertEqual(Hospital.objects.get(pk=hospital.pk).status, HospitalStatus.SUSPENDED)
        hospital.reactivate()
        self.assertEqual(Hospital.objects.get(pk=hospital.pk).status, HospitalStatus.ACTIVE)


class UserModelTests(TestCase):
    def test_email_is_lowercased_on_creation(self):
        user = create_user('Mixed.Case@Example.TEST', UserRole.PATIENT)
        self.assertEqual(user.email, 'mixed.case@example.test')

    def test_lookup_by_natural_key_ignores_case(self):
        user = create_user('person@example.test', UserRole.PATIENT)
        self.assertEqual(User.objects.get_by_natural_key('PERSON@example.test'), user)

    def test_missing_email_is_rejected(self):
        with self.assertRaises(ValueError):
            User.objects.create_user(email='', password='irrelevant-Pass1!')

    def test_superuser_defaults(self):
        superuser = User.objects.create_superuser('root@habs.test', 'Str0ng-Passw0rd!', full_name='Root')
        self.assertEqual(superuser.role, UserRole.SUPER_ADMIN)
        self.assertTrue(superuser.is_staff and superuser.is_superuser)

    def test_user_without_password_has_unusable_password(self):
        user = User.objects.create_user(email='invited@example.test', full_name='Invited')
        self.assertFalse(user.has_usable_password())


class AppointmentConstraintTests(TestCase):
    def setUp(self):
        self.hospital = create_hospital()
        self.doctor = create_doctor(self.hospital)
        self.first_patient = create_patient()
        self.second_patient = create_patient('another@example.test', 'Another Patient', '08055556666')
        self.appointment_date = future_date()
        create_schedule(self.doctor, self.appointment_date.weekday())

    def test_database_rejects_double_booking(self):
        create_appointment(self.doctor, self.first_patient, self.appointment_date)
        with self.assertRaises(IntegrityError), transaction.atomic():
            create_appointment(self.doctor, self.second_patient, self.appointment_date)

    def test_cancelled_slot_can_be_rebooked(self):
        create_appointment(self.doctor, self.first_patient, self.appointment_date, status=AppointmentStatus.CANCELLED)
        rebooked = create_appointment(self.doctor, self.second_patient, self.appointment_date)
        self.assertEqual(rebooked.status, AppointmentStatus.BOOKED)
