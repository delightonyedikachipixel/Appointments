from unittest.mock import patch

from core.models import AuditLog

from .helpers import HabsApiTestCase


class HealthTests(HabsApiTestCase):
    def test_health_is_public_and_reports_ok(self):
        response = self.client.get('/api/health/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'status': 'ok'})

    def test_health_reports_unavailable_when_the_database_is_down(self):
        with patch('core.views.system.connection.ensure_connection', side_effect=Exception('database down')):
            response = self.client.get('/api/health/')
        self.assertEqual(response.status_code, 503)


class AuditLogTests(HabsApiTestCase):
    def setUp(self):
        super().setUp()
        AuditLog.record(self.hospital_admin, 'CREATED_DEPARTMENT', 'Department', None, self.hospital)
        AuditLog.record(self.other_hospital_admin, 'CREATED_DEPARTMENT', 'Department', None, self.other_hospital)

    def listed_hospitals(self, user):
        self.authenticate(user)
        return {item['hospital'] for item in self.results_of(self.client.get('/api/audit-logs/'))}

    def test_super_admin_sees_everything(self):
        self.assertEqual(self.listed_hospitals(self.super_admin), {str(self.hospital.id), str(self.other_hospital.id)})

    def test_hospital_admin_sees_only_own_hospital(self):
        self.assertEqual(self.listed_hospitals(self.hospital_admin), {str(self.hospital.id)})

    def test_everyone_else_sees_nothing(self):
        for user in (self.receptionist, self.doctor.user, self.patient.user):
            self.assertEqual(self.listed_hospitals(user), set())

    def test_entries_include_the_actor_email(self):
        self.authenticate(self.hospital_admin)
        entry = self.results_of(self.client.get('/api/audit-logs/'))[0]
        self.assertEqual(entry['actor_email'], 'admin@lagosgeneral.test')

    def test_results_are_paginated(self):
        self.authenticate(self.super_admin)
        body = self.client.get('/api/audit-logs/?page_size=1').json()
        self.assertEqual((body['count'], len(body['results'])), (2, 1))
        self.assertIsNotNone(body['next'])
