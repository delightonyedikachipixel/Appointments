from unittest.mock import patch

from rest_framework.throttling import SimpleRateThrottle

from .helpers import DEFAULT_PASSWORD, HabsApiTestCase


class ThrottlingTests(HabsApiTestCase):
    def test_login_attempts_are_rate_limited(self):
        credentials = {'email': 'patient@example.test', 'password': 'wrong-password'}
        with patch.dict(SimpleRateThrottle.THROTTLE_RATES, {'login': '2/min'}):
            statuses = [
                self.client.post('/api/auth/login/', credentials, format='json').status_code for _ in range(3)
            ]
        self.assertEqual(statuses, [401, 401, 429])

    def test_hospital_applications_are_rate_limited(self):
        with patch.dict(SimpleRateThrottle.THROTTLE_RATES, {'public_signup': '2/hour'}):
            statuses = [
                self.client.post(
                    '/api/hospitals/',
                    {'name': f'Clinic {number}', 'address': 'Lagos', 'phone': '08000000000',
                     'email': f'clinic{number}@example.test'},
                    format='json',
                ).status_code
                for number in range(3)
            ]
        self.assertEqual(statuses, [201, 201, 429])

    def test_patient_registration_is_rate_limited(self):
        with patch.dict(SimpleRateThrottle.THROTTLE_RATES, {'public_signup': '1/hour'}):
            statuses = [
                self.client.post(
                    '/api/auth/register/',
                    {'email': f'person{number}@example.test', 'full_name': 'Person', 'password': DEFAULT_PASSWORD},
                    format='json',
                ).status_code
                for number in range(2)
            ]
        self.assertEqual(statuses, [201, 429])

    def test_health_check_is_never_throttled(self):
        with patch.dict(SimpleRateThrottle.THROTTLE_RATES, {'anon': '1/min'}):
            statuses = {self.client.get('/api/health/').status_code for _ in range(5)}
        self.assertEqual(statuses, {200})
