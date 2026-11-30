import re
from unittest.mock import patch

from core.models import UserRole

from .helpers import DEFAULT_PASSWORD, HabsApiTestCase, create_user


class LoginTests(HabsApiTestCase):
    def login(self, email, password=DEFAULT_PASSWORD):
        return self.client.post('/api/auth/login/', {'email': email, 'password': password}, format='json')

    def test_login_returns_tokens(self):
        response = self.login('admin@lagosgeneral.test')
        self.assertEqual(response.status_code, 200)
        self.assertIn('access', response.json())
        self.assertIn('refresh', response.json())

    def test_login_is_case_insensitive_for_email(self):
        self.assertEqual(self.login('ADMIN@LagosGeneral.test').status_code, 200)

    def test_wrong_password_is_rejected(self):
        self.assertEqual(self.login('admin@lagosgeneral.test', 'wrong-password').status_code, 401)

    def test_suspended_hospital_staff_cannot_log_in(self):
        self.hospital.suspend()
        self.assertEqual(self.login('admin@lagosgeneral.test').status_code, 401)

    def test_pending_hospital_staff_cannot_log_in(self):
        pending_hospital = self.other_hospital
        pending_hospital.status = 'PENDING'
        pending_hospital.save()
        self.assertEqual(self.login('admin@abujacare.test').status_code, 401)

    def test_patients_can_log_in_while_hospitals_are_suspended(self):
        self.hospital.suspend()
        self.assertEqual(self.login('patient@example.test').status_code, 200)

    def test_existing_token_stops_working_after_suspension(self):
        access_token = self.login('admin@lagosgeneral.test').json()['access']
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {access_token}')
        self.assertEqual(self.client.get('/api/auth/me/').status_code, 200)
        self.hospital.suspend()
        self.assertEqual(self.client.get('/api/auth/me/').status_code, 401)

    def test_inactive_user_cannot_log_in(self):
        self.receptionist.is_active = False
        self.receptionist.save()
        self.assertEqual(self.login('desk@lagosgeneral.test').status_code, 401)


class SessionTests(HabsApiTestCase):
    def obtain_tokens(self, email='patient@example.test'):
        return self.client.post(
            '/api/auth/login/', {'email': email, 'password': DEFAULT_PASSWORD}, format='json'
        ).json()

    def test_protected_endpoint_requires_authentication(self):
        self.assertEqual(self.client.get('/api/auth/me/').status_code, 401)

    def test_me_describes_the_current_user(self):
        self.authenticate(self.hospital_admin)
        profile = self.client.get('/api/auth/me/').json()
        self.assertEqual(profile['email'], 'admin@lagosgeneral.test')
        self.assertEqual(profile['role'], UserRole.HOSPITAL_ADMIN)
        self.assertEqual(profile['hospital_name'], 'Lagos General')

    def test_me_exposes_doctor_and_patient_identifiers(self):
        self.authenticate(self.doctor.user)
        self.assertEqual(self.client.get('/api/auth/me/').json()['doctor_id'], str(self.doctor.id))
        self.authenticate(self.patient.user)
        self.assertEqual(self.client.get('/api/auth/me/').json()['patient_id'], str(self.patient.id))

    def test_refresh_rotates_the_refresh_token(self):
        tokens = self.obtain_tokens()
        first_refresh = self.client.post('/api/auth/refresh/', {'refresh': tokens['refresh']}, format='json')
        self.assertEqual(first_refresh.status_code, 200)
        reused_refresh = self.client.post('/api/auth/refresh/', {'refresh': tokens['refresh']}, format='json')
        self.assertEqual(reused_refresh.status_code, 401)

    def test_logout_blacklists_the_refresh_token(self):
        tokens = self.obtain_tokens()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        logout_response = self.client.post('/api/auth/logout/', {'refresh': tokens['refresh']}, format='json')
        self.assertEqual(logout_response.status_code, 204)
        self.client.credentials()
        refresh_response = self.client.post('/api/auth/refresh/', {'refresh': tokens['refresh']}, format='json')
        self.assertEqual(refresh_response.status_code, 401)

    def test_logout_rejects_garbage_tokens(self):
        self.authenticate(self.patient.user)
        response = self.client.post('/api/auth/logout/', {'refresh': 'not-a-token'}, format='json')
        self.assertEqual(response.status_code, 400)

    def test_logout_rejects_another_users_token(self):
        other_users_tokens = self.obtain_tokens('second@example.test')
        self.authenticate(self.patient.user)
        response = self.client.post('/api/auth/logout/', {'refresh': other_users_tokens['refresh']}, format='json')
        self.assertEqual(response.status_code, 400)


class PatientRegistrationTests(HabsApiTestCase):
    registration_payload = {
        'email': 'new.patient@example.test',
        'full_name': 'New Patient',
        'password': DEFAULT_PASSWORD,
        'phone': '08077778888',
    }

    def test_patient_can_register_and_log_in(self):
        response = self.client.post('/api/auth/register/', self.registration_payload, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['role'], UserRole.PATIENT)
        login = self.client.post(
            '/api/auth/login/',
            {'email': 'new.patient@example.test', 'password': DEFAULT_PASSWORD},
            format='json',
        )
        self.assertEqual(login.status_code, 200)

    def test_registration_stores_a_normalized_phone_number(self):
        self.client.post('/api/auth/register/', self.registration_payload, format='json')
        from core.models import User

        self.assertEqual(User.objects.get(email='new.patient@example.test').phone, '2348077778888')

    def test_password_is_required_for_self_registration(self):
        payload = {key: value for key, value in self.registration_payload.items() if key != 'password'}
        self.assertEqual(self.client.post('/api/auth/register/', payload, format='json').status_code, 400)

    def test_weak_password_is_rejected(self):
        payload = {**self.registration_payload, 'password': '12345678'}
        self.assertEqual(self.client.post('/api/auth/register/', payload, format='json').status_code, 400)

    def test_duplicate_email_is_rejected_regardless_of_case(self):
        payload = {**self.registration_payload, 'email': 'PATIENT@example.test'}
        self.assertEqual(self.client.post('/api/auth/register/', payload, format='json').status_code, 400)


class PasswordLinkTests(HabsApiTestCase):
    @staticmethod
    def extract_credentials(sent_message):
        match = re.search(r'uid=([0-9a-f-]+)&token=([\w-]+)', sent_message)
        return match.group(1), match.group(2)

    def request_reset_message(self, email):
        with self.capture_sms() as sms_sender, self.captureOnCommitCallbacks(execute=True):
            response = self.client.post('/api/auth/forgot-password/', {'email': email}, format='json')
        return response, sms_sender

    def test_reset_message_is_sent_to_known_accounts(self):
        response, sms_sender = self.request_reset_message('patient@example.test')
        self.assertEqual(response.status_code, 200)
        phone_number, message_text = sms_sender.call_args.args
        self.assertEqual(phone_number, self.patient.user.phone)
        self.assertIn('/set-password?uid=', message_text)

    def test_unknown_accounts_get_the_same_response_without_a_message(self):
        response, sms_sender = self.request_reset_message('nobody@example.test')
        self.assertEqual(response.status_code, 200)
        sms_sender.assert_not_called()

    def test_password_can_be_changed_with_the_link(self):
        _, sms_sender = self.request_reset_message('patient@example.test')
        uid, token = self.extract_credentials(sms_sender.call_args.args[1])
        new_password = 'Another-Str0ng-Pass!'
        response = self.client.post(
            '/api/auth/set-password/', {'uid': uid, 'token': token, 'password': new_password}, format='json'
        )
        self.assertEqual(response.status_code, 200)
        login = self.client.post(
            '/api/auth/login/', {'email': 'patient@example.test', 'password': new_password}, format='json'
        )
        self.assertEqual(login.status_code, 200)

    def test_link_works_only_once(self):
        _, sms_sender = self.request_reset_message('patient@example.test')
        uid, token = self.extract_credentials(sms_sender.call_args.args[1])
        payload = {'uid': uid, 'token': token, 'password': 'Another-Str0ng-Pass!'}
        self.assertEqual(self.client.post('/api/auth/set-password/', payload, format='json').status_code, 200)
        payload['password'] = 'Yet-Another-Str0ng-Pass!'
        self.assertEqual(self.client.post('/api/auth/set-password/', payload, format='json').status_code, 400)

    def test_invalid_token_is_rejected(self):
        payload = {'uid': str(self.patient.user.pk), 'token': 'bad-token', 'password': 'Another-Str0ng-Pass!'}
        self.assertEqual(self.client.post('/api/auth/set-password/', payload, format='json').status_code, 400)

    def test_weak_new_password_is_rejected(self):
        _, sms_sender = self.request_reset_message('patient@example.test')
        uid, token = self.extract_credentials(sms_sender.call_args.args[1])
        payload = {'uid': uid, 'token': token, 'password': 'password'}
        self.assertEqual(self.client.post('/api/auth/set-password/', payload, format='json').status_code, 400)

    def test_invited_staff_can_set_their_first_password(self):
        self.authenticate(self.hospital_admin)
        with patch('core.notifications.send_sms_in_background') as sms_sender, self.captureOnCommitCallbacks(
            execute=True
        ):
            response = self.client.post(
                '/api/receptionists/',
                {'email': 'invited.desk@lagosgeneral.test', 'full_name': 'Invited Desk', 'phone': '08099990000'},
                format='json',
            )
        self.assertEqual(response.status_code, 201)
        uid, token = self.extract_credentials(sms_sender.call_args.args[1])
        self.client.force_authenticate(user=None)
        set_response = self.client.post(
            '/api/auth/set-password/', {'uid': uid, 'token': token, 'password': 'Fresh-Str0ng-Pass!'}, format='json'
        )
        self.assertEqual(set_response.status_code, 200)
        login = self.client.post(
            '/api/auth/login/',
            {'email': 'invited.desk@lagosgeneral.test', 'password': 'Fresh-Str0ng-Pass!'},
            format='json',
        )
        self.assertEqual(login.status_code, 200)


class RolePermissionTests(HabsApiTestCase):
    def test_patient_cannot_use_staff_endpoints(self):
        self.authenticate(self.patient.user)
        for path in ('/api/doctors/', '/api/departments/', '/api/staff/', '/api/schedules/', '/api/hospitals/'):
            self.assertEqual(self.client.get(path).status_code, 403, path)

    def test_receptionist_cannot_manage_staff(self):
        self.authenticate(self.receptionist)
        self.assertEqual(self.client.get('/api/doctors/').status_code, 403)
        self.assertEqual(self.client.get('/api/reports/appointments/').status_code, 403)

    def test_user_without_hospital_cannot_act_as_staff(self):
        orphan_admin = create_user('orphan@habs.test', UserRole.HOSPITAL_ADMIN)
        self.authenticate(orphan_admin)
        self.assertEqual(self.client.get('/api/doctors/').status_code, 403)
