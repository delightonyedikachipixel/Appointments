from core.models import AuditLog, HospitalStatus, User, UserRole

from .helpers import DEFAULT_PASSWORD, HabsApiTestCase, create_hospital


class HospitalApplicationTests(HabsApiTestCase):
    application_payload = {
        'name': 'Kano Clinic',
        'address': 'Nasarawa, Kano',
        'phone': '08099998888',
        'email': 'hello@kanoclinic.test',
    }

    def test_anyone_can_apply_and_starts_pending_without_code(self):
        response = self.client.post('/api/hospitals/', self.application_payload, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['status'], HospitalStatus.PENDING)
        self.assertIsNone(response.json()['code'])

    def test_applicant_cannot_choose_status_or_code(self):
        payload = {**self.application_payload, 'status': 'ACTIVE', 'code': 'HSP-FAKE01'}
        response = self.client.post('/api/hospitals/', payload, format='json')
        self.assertEqual(response.json()['status'], HospitalStatus.PENDING)
        self.assertIsNone(response.json()['code'])

    def test_duplicate_hospital_email_is_rejected(self):
        payload = {**self.application_payload, 'email': 'info@lagosgeneral.test'}
        self.assertEqual(self.client.post('/api/hospitals/', payload, format='json').status_code, 400)

    def test_only_super_admin_can_list_hospitals(self):
        self.assertEqual(self.client.get('/api/hospitals/').status_code, 401)
        self.authenticate(self.hospital_admin)
        self.assertEqual(self.client.get('/api/hospitals/').status_code, 403)
        self.authenticate(self.super_admin)
        response = self.client.get('/api/hospitals/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['count'], 2)

    def test_listing_can_be_filtered_by_status(self):
        pending_hospital = create_hospital('Pending Place', 'pending@place.test', approved=False)
        self.authenticate(self.super_admin)
        response = self.client.get('/api/hospitals/?status=pending')
        self.assertEqual([item['id'] for item in self.results_of(response)], [str(pending_hospital.id)])


class HospitalLifecycleTests(HabsApiTestCase):
    def setUp(self):
        super().setUp()
        self.pending_hospital = create_hospital('Pending Place', 'pending@place.test', approved=False)
        self.authenticate(self.super_admin)

    def test_approval_issues_code_and_is_audited(self):
        response = self.client.post(f'/api/hospitals/{self.pending_hospital.id}/approve/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], HospitalStatus.ACTIVE)
        self.assertRegex(response.json()['code'], r'^HSP-[0-9A-F]{6}$')
        self.assertTrue(AuditLog.objects.filter(action='APPROVED_HOSPITAL', actor=self.super_admin).exists())

    def test_suspend_and_reactivate(self):
        suspended = self.client.post(f'/api/hospitals/{self.hospital.id}/suspend/')
        self.assertEqual(suspended.json()['status'], HospitalStatus.SUSPENDED)
        reactivated = self.client.post(f'/api/hospitals/{self.hospital.id}/reactivate/')
        self.assertEqual(reactivated.json()['status'], HospitalStatus.ACTIVE)

    def test_hospital_admin_cannot_approve_hospitals(self):
        self.authenticate(self.hospital_admin)
        response = self.client.post(f'/api/hospitals/{self.pending_hospital.id}/approve/')
        self.assertEqual(response.status_code, 403)

    def test_admin_cannot_be_created_for_unapproved_hospital(self):
        response = self.client.post(
            f'/api/hospitals/{self.pending_hospital.id}/create-admin/',
            {'email': 'first.admin@place.test', 'full_name': 'First Admin', 'password': DEFAULT_PASSWORD},
            format='json',
        )
        self.assertEqual(response.status_code, 400)

    def test_admin_is_created_for_active_hospital(self):
        response = self.client.post(
            f'/api/hospitals/{self.hospital.id}/create-admin/',
            {'email': 'second.admin@lagosgeneral.test', 'full_name': 'Second Admin', 'password': DEFAULT_PASSWORD},
            format='json',
        )
        self.assertEqual(response.status_code, 201)
        created_admin = User.objects.get(email='second.admin@lagosgeneral.test')
        self.assertEqual(created_admin.role, UserRole.HOSPITAL_ADMIN)
        self.assertEqual(created_admin.hospital_id, self.hospital.id)

    def test_admin_creation_requires_password_or_phone(self):
        response = self.client.post(
            f'/api/hospitals/{self.hospital.id}/create-admin/',
            {'email': 'nobody@lagosgeneral.test', 'full_name': 'No Credentials'},
            format='json',
        )
        self.assertEqual(response.status_code, 400)


class HospitalLookupTests(HabsApiTestCase):
    def test_lookup_by_code_lists_departments_and_active_doctors(self):
        response = self.client.get(f'/api/lookup/?code={self.hospital.code.lower()}')
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body['name'], 'Lagos General')
        doctor_entry = body['departments'][0]['doctors'][0]
        self.assertEqual(doctor_entry['id'], str(self.doctor.id))
        self.assertNotIn('email', doctor_entry)
        self.assertNotIn('license_number', doctor_entry)

    def test_deactivated_doctors_are_hidden(self):
        self.doctor.user.is_active = False
        self.doctor.user.save()
        body = self.client.get(f'/api/lookup/?code={self.hospital.code}').json()
        self.assertEqual(body['departments'][0]['doctors'], [])

    def test_pending_or_unknown_hospitals_are_not_found(self):
        pending_hospital = create_hospital('Pending Place', 'pending@place.test', approved=False)
        pending_hospital.code = 'HSP-PEND01'
        pending_hospital.save()
        self.assertEqual(self.client.get('/api/lookup/?code=HSP-PEND01').status_code, 404)
        self.assertEqual(self.client.get('/api/lookup/?code=HSP-NOPE00').status_code, 404)

    def test_search_by_name(self):
        response = self.client.get('/api/lookup/?q=abuja')
        self.assertEqual([item['name'] for item in response.json()], ['Abuja Care'])

    def test_search_requires_a_query(self):
        self.assertEqual(self.client.get('/api/lookup/').status_code, 400)
        self.assertEqual(self.client.get('/api/lookup/?q=a').status_code, 400)
