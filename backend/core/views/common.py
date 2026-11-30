from django.conf import settings


def with_debug_password_link(response_data, password_link):
    payload = dict(response_data)
    if password_link and settings.DEBUG:
        payload['invite_link'] = password_link
    return payload
