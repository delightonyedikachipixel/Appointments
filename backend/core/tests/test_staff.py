from core.models import Appointment, AppointmentStatus, AuditLog, Department, Doctor, User, UserRole

from .helpers import DEFAULT_PASSWORD, HabsApiTestCase, create_appointment, create_department


class DepartmentTests(HabsApiTestCase):
    def setUp(self):
        super().setUp()
        self.authenticate(self.hospital_admin)

    def test_department_is_created_inside_the_admins_hospital(self):
        response = self.client.post('/api/departments/', {'name': 'Surgery'}, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['hospital'], str(self.hospital.id))
        self.assertTrue(AuditLog.objects.filter(action='CREATED_DEPARTMENT').exists())

    def test_client_cannot_choose_the_hospital(self):
        response = self.client.post(
            '/api/departments/', {'name': 'Surgery', 'hospital': str(self.other_hospital.id)}, format='json'
        )
        self.assertEqual(response.json()['hospital'], str(self.hospital.id))

    def test_departments_are_scoped_to_the_admins_hospital(self):
        other_department = create_department(self.other_hospital, 'Cardiology')
        listed_ids = [item['id'] for item in self.results_of(self.client.get('/api/departments/'))]
        self.assertIn(str(self.department.id), listed_ids)
        self.assertNotIn(str(other_department.id), listed_ids)

    def test_other_hospitals_department_cannot_be_edited_or_deleted(self):
        other_department = create_department(self.other_hospital, 'Cardiology')
        self.assertEqual(
            self.client.patch(f'/api/departments/{other_department.id}/', {'name': 'x'}, format='json').status_code,
            404,
        )
        self.assertEqual(self.client.delete(f'/api/departments/{other_department.id}/').status_code, 404)

    def test_department_can_be_renamed(self):
        response = self.client.patch(f'/api/departments/{self.department.id}/', {'name': 'Neonatal'}, format='json')
        self.assertEqual(response.json()['name'], 'Neonatal')

    def test_department_with_doctors_cannot_be_deleted(self):
        self.assertEqual(self.client.delete(f'/api/departments/{self.department.id}/').status_code, 409)
        self.assertTrue(Department.objects.filter(pk=self.department.pk).exists())

    def test_empty_department_can_be_deleted(self):
        empty_department = create_department(self.hospital, 'Empty')
        self.assertEqual(self.client.delete(f'/api/departments/{empty_department.id}/').status_code, 204)


class DoctorTests(HabsApiTestCase):
    def setUp(self):
        super().setUp()
        self.authenticate(self.hospital_admin)
        self.new_doctor_payload = {
            'email': 'new.doctor@lagosgeneral.test',
            'full_name': 'Dr New Doctor',
            'password': DEFAULT_PASSWORD,
            'department': str(self.department.id),
            'specialization': 'Surgery',
            'license_number': 'MDCN-99999',
        }

    def test_doctor_is_registered_inside_the_admins_hospital(self):
        response = self.client.post('/api/doctors/', self.new_doctor_payload, format='json')
        self.assertEqual(response.status_code, 201)
        doctor_user = User.objects.get(email='new.doctor@lagosgeneral.test')
        self.assertEqual(doctor_user.role, UserRole.DOCTOR)
        self.assertEqual(doctor_user.hospital_id, self.hospital.id)
        self.assertTrue(AuditLog.objects.filter(action='CREATED_DOCTOR').exists())

    def test_failed_registration_leaves_no_orphan_user(self):
        payload = {**self.new_doctor_payload, 'department': '00000000-0000-0000-0000-000000000000'}
        self.assertEqual(self.client.post('/api/doctors/', payload, format='json').status_code, 400)
        self.assertFalse(User.objects.filter(email='new.doctor@lagosgeneral.test').exists())

    def test_doctor_cannot_be_attached_to_another_hospitals_department(self):
        foreign_department = create_department(self.other_hospital, 'Cardiology')
        payload = {**self.new_doctor_payload, 'department': str(foreign_department.id)}
        response = self.client.post('/api/doctors/', payload, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Doctor.objects.filter(user__email='new.doctor@lagosgeneral.test').exists())

    def test_invitation_message_is_sent_when_only_a_phone_is_given(self):
        payload = {key: value for key, value in self.new_doctor_payload.items() if key != 'password'}
        payload['phone'] = '08012340000'
        with self.capture_sms() as sms_sender, self.captureOnCommitCallbacks(execute=True):
            response = self.client.post('/api/doctors/', payload, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertFalse(User.objects.get(email='new.doctor@lagosgeneral.test').has_usable_password())
        phone_number, message_text = sms_sender.call_args.args
        self.assertEqual(phone_number, '2348012340000')
        self.assertIn('/set-password?uid=', message_text)

    def test_doctors_are_scoped_to_the_admins_hospital(self):
        self.authenticate(self.other_hospital_admin)
        self.assertEqual(self.client.get('/api/doctors/').json()['count'], 0)
        self.assertEqual(self.client.get(f'/api/doctors/{self.doctor.id}/').status_code, 404)

    def test_doctor_details_can_be_updated(self):
        response = self.client.patch(
            f'/api/doctors/{self.doctor.id}/', {'specialization': 'Neonatology'}, format='json'
        )
        self.assertEqual(response.json()['specialization'], 'Neonatology')

    def test_doctor_cannot_be_moved_to_a_foreign_department(self):
        foreign_department = create_department(self.other_hospital, 'Cardiology')
        response = self.client.patch(
            f'/api/doctors/{self.doctor.id}/', {'department': str(foreign_department.id)}, format='json'
        )
        self.assertEqual(response.status_code, 400)


class ReceptionistAndStaffTests(HabsApiTestCase):
    def setUp(self):
        super().setUp()
        self.authenticate(self.hospital_admin)

    def test_receptionist_is_created_for_the_admins_hospital(self):
        response = self.client.post(
            '/api/receptionists/',
            {'email': 'new.desk@lagosgeneral.test', 'full_name': 'New Desk', 'password': DEFAULT_PASSWORD},
            format='json',
        )
        self.assertEqual(response.status_code, 201)
        created_user = User.objects.get(email='new.desk@lagosgeneral.test')
        self.assertEqual((created_user.role, created_user.hospital_id), (UserRole.RECEPTIONIST, self.hospital.id))

    def test_staff_list_excludes_the_requester_and_other_hospitals(self):
        listed_emails = {item['email'] for item in self.results_of(self.client.get('/api/staff/'))}
        self.assertIn('desk@lagosgeneral.test', listed_emails)
        self.assertIn('doctor@lagosgeneral.test', listed_emails)
        self.assertNotIn('admin@lagosgeneral.test', listed_emails)
        self.assertNotIn('admin@abujacare.test', listed_emails)

    def test_deactivated_staff_member_is_locked_out(self):
        response = self.client.post(f'/api/staff/{self.receptionist.id}/deactivate/')
        self.assertEqual(response.status_code, 200)
        login = self.client.post(
            '/api/auth/login/', {'email': 'desk@lagosgeneral.test', 'password': DEFAULT_PASSWORD}, format='json'
        )
        self.assertEqual(login.status_code, 401)

    def test_reactivation_restores_access(self):
        self.client.post(f'/api/staff/{self.receptionist.id}/deactivate/')
        self.client.post(f'/api/staff/{self.receptionist.id}/reactivate/')
        login = self.client.post(
            '/api/auth/login/', {'email': 'desk@lagosgeneral.test', 'password': DEFAULT_PASSWORD}, format='json'
        )
        self.assertEqual(login.status_code, 200)

    def test_deactivating_a_doctor_cancels_upcoming_bookings_and_notifies_patients(self):
        booked = create_appointment(self.doctor, self.patient, self.booking_date)
        completed = create_appointment(
            self.doctor, self.other_patient, self.booking_date, start_time=booked.start_time.replace(minute=30),
            status=AppointmentStatus.COMPLETED,
        )
        with self.capture_sms() as sms_sender, self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(f'/api/staff/{self.doctor.user.id}/deactivate/')
        self.assertEqual(response.json()['cancelled_appointments'], 1)
        booked.refresh_from_db()
        completed.refresh_from_db()
        self.assertEqual(booked.status, AppointmentStatus.CANCELLED)
        self.assertEqual(completed.status, AppointmentStatus.COMPLETED)
        self.assertEqual(sms_sender.call_count, 1)
        self.assertIn('Cancelled, doctor unavailable', sms_sender.call_args.args[1])

    def test_staff_of_other_hospitals_cannot_be_deactivated(self):
        response = self.client.post(f'/api/staff/{self.other_hospital_admin.id}/deactivate/')
        self.assertEqual(response.status_code, 404)
        self.other_hospital_admin.refresh_from_db()
        self.assertTrue(self.other_hospital_admin.is_active)

    def test_admin_cannot_deactivate_themselves(self):
        self.assertEqual(self.client.post(f'/api/staff/{self.hospital_admin.id}/deactivate/').status_code, 404)

    def test_bookings_survive_in_database_after_doctor_deactivation(self):
        create_appointment(self.doctor, self.patient, self.booking_date)
        self.client.post(f'/api/staff/{self.doctor.user.id}/deactivate/')
        self.assertEqual(Appointment.objects.count(), 1)
