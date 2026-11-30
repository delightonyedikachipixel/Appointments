from unittest.mock import MagicMock, patch

import requests
from django.test import SimpleTestCase, override_settings

from core.sms import normalize_phone, send_sms


class NormalizePhoneTests(SimpleTestCase):
    def test_local_eleven_digit_number(self):
        self.assertEqual(normalize_phone('08012345678'), '2348012345678')

    def test_international_format_with_plus_and_spaces(self):
        self.assertEqual(normalize_phone('+234 801 234 5678'), '2348012345678')

    def test_ten_digit_number_without_leading_zero(self):
        self.assertEqual(normalize_phone('8012345678'), '2348012345678')

    def test_empty_values(self):
        self.assertIsNone(normalize_phone(''))
        self.assertIsNone(normalize_phone(None))
        self.assertIsNone(normalize_phone('not a number'))


class SendSmsTests(SimpleTestCase):
    def test_returns_false_without_a_recipient(self):
        self.assertFalse(send_sms('', 'Hello'))

    @override_settings(SMS_BACKEND='console')
    def test_console_backend_prints_message(self):
        with patch('builtins.print') as mocked_print:
            self.assertTrue(send_sms('08012345678', 'Hello there'))
        printed_text = mocked_print.call_args.args[0]
        self.assertIn('2348012345678', printed_text)
        self.assertIn('Hello there', printed_text)

    @override_settings(
        SMS_BACKEND='termii',
        TERMII_API_KEY='key-123',
        TERMII_SENDER_ID='HABS',
        TERMII_CHANNEL='generic',
        TERMII_BASE_URL='https://sms.example.test',
    )
    def test_termii_backend_posts_expected_payload(self):
        successful_response = MagicMock(ok=True)
        with patch('core.sms.requests.post', return_value=successful_response) as mocked_post:
            self.assertTrue(send_sms('08012345678', 'Booked'))
        called_url = mocked_post.call_args.args[0]
        sent_payload = mocked_post.call_args.kwargs['json']
        self.assertEqual(called_url, 'https://sms.example.test/api/sms/send')
        self.assertEqual(sent_payload['to'], '2348012345678')
        self.assertEqual(sent_payload['from'], 'HABS')
        self.assertEqual(sent_payload['sms'], 'Booked')
        self.assertEqual(sent_payload['api_key'], 'key-123')
        self.assertEqual(sent_payload['channel'], 'generic')

    @override_settings(SMS_BACKEND='termii')
    def test_termii_rejection_returns_false(self):
        rejected_response = MagicMock(ok=False, status_code=400, text='bad request')
        with patch('core.sms.requests.post', return_value=rejected_response):
            self.assertFalse(send_sms('08012345678', 'Booked'))

    @override_settings(SMS_BACKEND='termii')
    def test_network_failure_returns_false(self):
        with patch('core.sms.requests.post', side_effect=requests.ConnectionError()):
            self.assertFalse(send_sms('08012345678', 'Booked'))
