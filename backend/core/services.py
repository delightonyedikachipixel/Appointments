from django.db import transaction

from .models import Patient, User, UserRole
from .notifications import send_password_link


def provision_user(validated_data, role, hospital=None):
    chosen_password = validated_data.get('password')
    user = User.objects.create_user(
        email=validated_data['email'],
        password=chosen_password,
        full_name=validated_data['full_name'],
        phone=validated_data.get('phone', ''),
        role=role,
        hospital=hospital,
    )
    password_link = None if chosen_password else send_password_link(user, 'Welcome to HABS.')
    return user, password_link


def provision_patient(validated_data):
    with transaction.atomic():
        user, password_link = provision_user(validated_data, UserRole.PATIENT)
        patient = Patient.objects.create(
            user=user,
            date_of_birth=validated_data.get('date_of_birth'),
            gender=validated_data.get('gender', ''),
            address=validated_data.get('address', ''),
        )
    return patient, password_link
