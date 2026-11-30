from core.models import AuditLog, User, UserRole

from .helpers import HabsApiTestCase, create_appointment, create_patient


class FrontDeskPatientTests(HabsApiTestCase):
    def setUp(self):
        super().setUp()
        self.authenticate(self.receptionist)

    def test_walk_in_patient_can_be_registered_without_a_password(self):
        with self.capture_sms() as sms_sender, self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                '/api/patients/',
                {'email': 'walkin@example.test', 'full_name': 'Walk In', 'phone': '0801 999 0000'},
                format='json',
            )
        self.assertEqual(response.status_code, 201)
        walk_in_user = User.objects.get(email='walkin@example.test')
        self.assertEqual(walk_in_user.role, UserRole.PATIENT)
        self.assertEqual(walk_in_user.phone, '2348019990000')
        self.assertFalse(walk_in_user.has_usable_password())
        self.assertIn('/set-password?uid=', sms_sender.call_args.args[1])
        self.assertTrue(AuditLog.objects.filter(action='REGISTERED_PATIENT').exists())

    def test_patient_without_any_contact_method_can_still_be_registered(self):
        response = self.client.post(
            '/api/patients/', {'email': 'silent@example.test', 'full_name': 'Silent Patient'}, format='json'
        )
        self.assertEqual(response.status_code, 201)

    def test_duplicate_email_is_rejected(self):
        response = self.client.post(
            '/api/patients/', {'email': 'patient@example.test', 'full_name': 'Duplicate'}, format='json'
        )
        self.assertEqual(response.status_code, 400)

    def test_lookup_by_exact_phone_finds_patients_of_any_hospital(self):
        response = self.client.get('/api/patients/?phone=0801 111 2222')
        self.assertEqual([item['id'] for item in self.results_of(response)], [str(self.patient.id)])

    def test_text_search_only_covers_patients_seen_at_this_hospital(self):
        create_appointment(self.doctor, self.patient, self.booking_date)
        known = self.client.get('/api/patients/?q=amaka')
        unknown = self.client.get('/api/patients/?q=chidi')
        self.assertEqual(len(self.results_of(known)), 1)
        self.assertEqual(self.results_of(unknown), [])

    def test_search_without_a_query_returns_nothing(self):
        self.assertEqual(self.results_of(self.client.get('/api/patients/')), [])
        self.assertEqual(self.results_of(self.client.get('/api/patients/?q=a')), [])

    def test_search_results_expose_only_minimal_fields(self):
        result = self.results_of(self.client.get('/api/patients/?phone=08011112222'))[0]
        self.assertEqual(set(result), {'id', 'full_name', 'phone'})

    def test_registered_patient_can_be_booked_by_the_desk(self):
        created = self.client.post(
            '/api/patients/', {'email': 'walkin@example.test', 'full_name': 'Walk In', 'phone': '08019990000'},
            format='json',
        ).json()
        response = self.book_as(self.receptionist, patient=created['id'])
        self.assertEqual(response.status_code, 201)

    def test_patients_and_doctors_cannot_use_the_directory(self):
        for user in (self.patient.user, self.doctor.user):
            self.authenticate(user)
            self.assertEqual(self.client.get('/api/patients/?phone=08011112222').status_code, 403)
