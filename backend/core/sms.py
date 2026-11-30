import logging
import re
import threading

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

NIGERIA_COUNTRY_CODE = '234'
SMS_REQUEST_TIMEOUT_SECONDS = 10


def normalize_phone(raw_phone_number):
    digits_only = re.sub(r'\D', '', raw_phone_number or '')
    if len(digits_only) == 11 and digits_only.startswith('0'):
        digits_only = NIGERIA_COUNTRY_CODE + digits_only[1:]
    elif len(digits_only) == 10:
        digits_only = NIGERIA_COUNTRY_CODE + digits_only
    return digits_only or None


def send_sms(raw_phone_number, message_text):
    recipient_number = normalize_phone(raw_phone_number)
    if not recipient_number:
        return False
    if settings.SMS_BACKEND != 'termii':
        print(f'[SMS -> {recipient_number}] {message_text}', flush=True)
        return True
    try:
        response = requests.post(
            f'{settings.TERMII_BASE_URL}/api/sms/send',
            json={
                'to': recipient_number,
                'from': settings.TERMII_SENDER_ID,
                'sms': message_text,
                'type': 'plain',
                'channel': settings.TERMII_CHANNEL,
                'api_key': settings.TERMII_API_KEY,
            },
            timeout=SMS_REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException:
        logger.exception('SMS request to %s failed', recipient_number)
        return False
    if not response.ok:
        logger.warning('SMS to %s rejected: %s %s', recipient_number, response.status_code, response.text[:200])
    return response.ok


def send_sms_in_background(raw_phone_number, message_text):
    threading.Thread(target=send_sms, args=(raw_phone_number, message_text), daemon=True).start()
