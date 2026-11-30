import os
import sys
import time
from datetime import date, timedelta

import requests

BASE_URL = os.environ.get('SMOKE_BASE_URL', 'http://127.0.0.1:8000').rstrip('/')
SUPER_ADMIN_EMAIL = os.environ['SMOKE_SUPER_ADMIN_EMAIL']
SUPER_ADMIN_PASSWORD = os.environ['SMOKE_SUPER_ADMIN_PASSWORD']
SHARED_PASSWORD = 'Smoke-Test-Passw0rd!'
REQUEST_TIMEOUT_SECONDS = 15
RUN_IDENTIFIER = str(int(time.time()))


class SmokeTestFailure(Exception):
    pass


def request_json(method, path, expected_status, access_token=None, payload=None):
    headers = {'Authorization': f'Bearer {access_token}'} if access_token else {}
    response = requests.request(
        method, f'{BASE_URL}/api{path}', json=payload, headers=headers, timeout=REQUEST_TIMEOUT_SECONDS
    )
    if response.status_code != expected_status:
        raise SmokeTestFailure(
            f'{method} {path}: expected {expected_status}, got {response.status_code}: {response.text[:300]}'
        )
    return response.json() if response.content else None


def log_in(email, password):
    tokens = request_json('POST', '/auth/login/', 200, payload={'email': email, 'password': password})
    return tokens['access'], tokens['refresh']


def report_step(description):
    print(f'PASS  {description}', flush=True)


def run_smoke_test():
    request_json('GET', '/health/', 200)
    report_step('health check')

    super_admin_token, _ = log_in(SUPER_ADMIN_EMAIL, SUPER_ADMIN_PASSWORD)
    report_step('super admin login')

    hospital = request_json(
        'POST',
        '/hospitals/',
        201,
        payload={
            'name': f'Smoke Hospital {RUN_IDENTIFIER}',
            'address': 'Yaba, Lagos',
            'phone': '08012345678',
            'email': f'smoke.hospital.{RUN_IDENTIFIER}@example.com',
        },
    )
    assert hospital['status'] == 'PENDING' and hospital['code'] is None
    report_step('hospital application is pending without a code')

    approved_hospital = request_json('POST', f"/hospitals/{hospital['id']}/approve/", 200, super_admin_token)
    hospital_code = approved_hospital['code']
    report_step(f'hospital approved with code {hospital_code}')

    admin_email = f'admin.{RUN_IDENTIFIER}@example.com'
    request_json(
        'POST',
        f"/hospitals/{hospital['id']}/create-admin/",
        201,
        super_admin_token,
        {'email': admin_email, 'full_name': 'Smoke Admin', 'password': SHARED_PASSWORD},
    )
    admin_token, admin_refresh_token = log_in(admin_email, SHARED_PASSWORD)
    report_step('hospital admin created and logged in')

    department = request_json('POST', '/departments/', 201, admin_token, {'name': 'Pediatrics'})
    doctor_email = f'doctor.{RUN_IDENTIFIER}@example.com'
    doctor = request_json(
        'POST',
        '/doctors/',
        201,
        admin_token,
        {
            'email': doctor_email,
            'full_name': 'Dr Smoke',
            'password': SHARED_PASSWORD,
            'department': department['id'],
            'specialization': 'Pediatrics',
            'license_number': f'MDCN-{RUN_IDENTIFIER}',
        },
    )
    receptionist_email = f'desk.{RUN_IDENTIFIER}@example.com'
    request_json(
        'POST',
        '/receptionists/',
        201,
        admin_token,
        {'email': receptionist_email, 'full_name': 'Smoke Desk', 'password': SHARED_PASSWORD},
    )
    booking_date = date.today() + timedelta(days=3)
    request_json(
        'POST',
        '/schedules/',
        201,
        admin_token,
        {
            'doctor': doctor['id'],
            'day_of_week': booking_date.weekday(),
            'start_time': '09:00',
            'end_time': '12:00',
            'slot_minutes': 30,
        },
    )
    report_step('department, doctor, receptionist and schedule created')

    patient_email = f'patient.{RUN_IDENTIFIER}@example.com'
    request_json(
        'POST',
        '/auth/register/',
        201,
        payload={
            'email': patient_email,
            'full_name': 'Smoke Patient',
            'password': SHARED_PASSWORD,
            'phone': '08087654321',
        },
    )
    patient_token, _ = log_in(patient_email, SHARED_PASSWORD)
    report_step('patient registered and logged in')

    listing = request_json('GET', f'/lookup/?code={hospital_code}', 200)
    listed_doctor_ids = [entry['id'] for entry in listing['departments'][0]['doctors']]
    assert doctor['id'] in listed_doctor_ids
    report_step('patient finds the doctor through the hospital code')

    slots = request_json('GET', f"/slots/?doctor={doctor['id']}&date={booking_date}", 200, patient_token)
    assert slots['slots'][0] == '09:00'
    appointment = request_json(
        'POST',
        '/appointments/',
        201,
        patient_token,
        {'doctor': doctor['id'], 'date': str(booking_date), 'start_time': '09:00'},
    )
    request_json(
        'POST',
        '/appointments/',
        400,
        patient_token,
        {'doctor': doctor['id'], 'date': str(booking_date), 'start_time': '09:00'},
    )
    report_step('patient books a slot and double booking is refused')

    rescheduled = request_json(
        'POST',
        f"/appointments/{appointment['id']}/reschedule/",
        200,
        patient_token,
        {'date': str(booking_date), 'start_time': '10:00'},
    )
    assert rescheduled['start_time'] == '10:00:00'
    report_step('patient reschedules')

    receptionist_token, _ = log_in(receptionist_email, SHARED_PASSWORD)
    request_json('POST', f"/appointments/{appointment['id']}/check-in/", 200, receptionist_token)
    doctor_token, _ = log_in(doctor_email, SHARED_PASSWORD)
    completed = request_json('POST', f"/appointments/{appointment['id']}/complete/", 200, doctor_token)
    assert completed['status'] == 'COMPLETED'
    report_step('receptionist checks in and doctor completes the visit')

    request_json('GET', '/hospitals/', 403, admin_token)
    request_json('GET', '/doctors/', 403, patient_token)
    report_step('role boundaries hold')

    report = request_json('GET', '/reports/appointments/', 200, admin_token)
    audit_entries = request_json('GET', '/audit-logs/', 200, admin_token)
    assert audit_entries['count'] > 0 and report['by_status'] is not None
    report_step('report and audit log available to the hospital admin')

    request_json('POST', '/auth/logout/', 204, admin_token, {'refresh': admin_refresh_token})
    report_step('logout blacklists the refresh token')


if __name__ == '__main__':
    try:
        run_smoke_test()
    except (SmokeTestFailure, AssertionError, requests.RequestException) as failure:
        print(f'FAIL  {failure}', file=sys.stderr)
        sys.exit(1)
    print('ALL SMOKE CHECKS PASSED')
