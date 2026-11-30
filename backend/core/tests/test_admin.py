from django.test import TestCase

from core.models import User

from .helpers import create_hospital


class AdminSiteTests(TestCase):
    def setUp(self):
        self.superuser = User.objects.create_superuser('root@habs.test', 'Str0ng-Passw0rd!', full_name='Root')
        self.client.force_login(self.superuser)
        create_hospital()

    def test_admin_pages_render(self):
        for path in (
            '/admin/',
            '/admin/core/user/',
            '/admin/core/user/add/',
            '/admin/core/hospital/',
            '/admin/core/appointment/',
            '/admin/core/auditlog/',
        ):
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_user_change_page_renders(self):
        self.assertEqual(self.client.get(f'/admin/core/user/{self.superuser.pk}/change/').status_code, 200)

    def test_audit_log_is_read_only_in_admin(self):
        self.assertEqual(self.client.get('/admin/core/auditlog/add/').status_code, 403)
