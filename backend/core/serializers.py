from datetime import timedelta

from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework import serializers

from .models import (
    Appointment,
    AuditLog,
    Department,
    Doctor,
    DoctorSchedule,
    DoctorTimeOff,
    Hospital,
    Patient,
    User,
)

MAXIMUM_REPORT_DAYS = 366
DEFAULT_REPORT_DAYS = 30


def require_same_hospital(object_hospital_id, request, error_message):
    if object_hospital_id != request.user.hospital_id:
        raise serializers.ValidationError(error_message)


def validate_password_strength(raw_password):
    try:
        password_validation.validate_password(raw_password)
    except DjangoValidationError as validation_error:
        raise serializers.ValidationError(list(validation_error.messages))
    return raw_password


class HospitalSerializer(serializers.ModelSerializer):
    class Meta:
        model = Hospital
        fields = ['id', 'code', 'name', 'address', 'phone', 'email', 'status', 'created_at']
        read_only_fields = ['id', 'code', 'status', 'created_at']


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'email', 'full_name', 'phone', 'role', 'hospital', 'is_active']
        read_only_fields = fields


class NewAccountSerializer(serializers.Serializer):
    requires_password_or_phone = True

    email = serializers.EmailField()
    full_name = serializers.CharField(max_length=255)
    phone = serializers.CharField(max_length=30, required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, required=False)

    def validate_email(self, email):
        if User.objects.filter(email__iexact=email).exists():
            raise serializers.ValidationError('A user with this email already exists.')
        return email

    def validate_password(self, raw_password):
        return validate_password_strength(raw_password)

    def validate(self, attributes):
        can_receive_credentials = attributes.get('password') or attributes.get('phone')
        if self.requires_password_or_phone and not can_receive_credentials:
            raise serializers.ValidationError('Provide a password, or a phone number so an invitation can be sent.')
        return attributes


class CreateHospitalAdminSerializer(NewAccountSerializer):
    pass


class CreateReceptionistSerializer(NewAccountSerializer):
    pass


class CreateDoctorSerializer(NewAccountSerializer):
    department = serializers.PrimaryKeyRelatedField(queryset=Department.objects.all())
    specialization = serializers.CharField(max_length=255)
    license_number = serializers.CharField(max_length=100)

    def validate_department(self, department):
        require_same_hospital(department.hospital_id, self.context['request'], 'Department not found.')
        return department


class RegisterPatientSerializer(NewAccountSerializer):
    requires_password_or_phone = False

    date_of_birth = serializers.DateField(required=False)
    gender = serializers.CharField(max_length=20, required=False, allow_blank=True)
    address = serializers.CharField(max_length=255, required=False, allow_blank=True)


class DepartmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Department
        fields = ['id', 'name', 'hospital']
        read_only_fields = ['id', 'hospital']


class DoctorSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source='user.email', read_only=True)
    full_name = serializers.CharField(source='user.full_name', read_only=True)
    is_active = serializers.BooleanField(source='user.is_active', read_only=True)

    class Meta:
        model = Doctor
        fields = ['id', 'email', 'full_name', 'is_active', 'department', 'specialization', 'license_number']

    def validate_department(self, department):
        require_same_hospital(department.hospital_id, self.context['request'], 'Department not found.')
        return department


class DoctorScheduleSerializer(serializers.ModelSerializer):
    class Meta:
        model = DoctorSchedule
        fields = ['id', 'doctor', 'day_of_week', 'start_time', 'end_time', 'slot_minutes']
        read_only_fields = ['id']

    def validate_doctor(self, doctor):
        require_same_hospital(doctor.department.hospital_id, self.context['request'], 'Doctor not found.')
        return doctor

    def validate_day_of_week(self, day_of_week):
        if not 0 <= day_of_week <= 6:
            raise serializers.ValidationError('Use 0 (Monday) to 6 (Sunday).')
        return day_of_week

    def validate_slot_minutes(self, slot_minutes):
        if not 5 <= slot_minutes <= 240:
            raise serializers.ValidationError('Use between 5 and 240 minutes.')
        return slot_minutes

    def validate(self, attributes):
        existing_schedule = self.instance
        doctor = attributes.get('doctor', existing_schedule.doctor if existing_schedule else None)
        day_of_week = attributes.get('day_of_week', existing_schedule.day_of_week if existing_schedule else None)
        start_time = attributes.get('start_time', existing_schedule.start_time if existing_schedule else None)
        end_time = attributes.get('end_time', existing_schedule.end_time if existing_schedule else None)
        if end_time <= start_time:
            raise serializers.ValidationError('end_time must be after start_time.')
        overlapping_schedules = DoctorSchedule.objects.filter(
            doctor=doctor, day_of_week=day_of_week, start_time__lt=end_time, end_time__gt=start_time
        )
        if existing_schedule:
            overlapping_schedules = overlapping_schedules.exclude(id=existing_schedule.id)
        if overlapping_schedules.exists():
            raise serializers.ValidationError('This overlaps an existing schedule for that doctor on that day.')
        return attributes


class DoctorTimeOffSerializer(serializers.ModelSerializer):
    class Meta:
        model = DoctorTimeOff
        fields = ['id', 'doctor', 'date', 'reason']
        read_only_fields = ['id']

    def validate_doctor(self, doctor):
        require_same_hospital(doctor.department.hospital_id, self.context['request'], 'Doctor not found.')
        return doctor

    def validate(self, attributes):
        if attributes['date'] < timezone.localdate():
            raise serializers.ValidationError('Date is in the past.')
        if DoctorTimeOff.objects.filter(doctor=attributes['doctor'], date=attributes['date']).exists():
            raise serializers.ValidationError('That day is already marked as time off.')
        return attributes


class PatientSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(source='user.full_name', read_only=True)
    phone = serializers.CharField(source='user.phone', read_only=True)

    class Meta:
        model = Patient
        fields = ['id', 'full_name', 'phone']


class AppointmentSerializer(serializers.ModelSerializer):
    doctor_name = serializers.CharField(source='doctor.user.full_name', read_only=True)
    patient_name = serializers.CharField(source='patient.user.full_name', read_only=True)
    hospital_name = serializers.CharField(source='hospital.name', read_only=True)

    class Meta:
        model = Appointment
        fields = [
            'id',
            'hospital',
            'hospital_name',
            'doctor',
            'doctor_name',
            'patient',
            'patient_name',
            'date',
            'start_time',
            'end_time',
            'status',
            'source',
            'notes',
        ]


class BookAppointmentSerializer(serializers.Serializer):
    doctor = serializers.PrimaryKeyRelatedField(queryset=Doctor.objects.all())
    date = serializers.DateField()
    start_time = serializers.TimeField()
    notes = serializers.CharField(required=False, allow_blank=True)
    patient = serializers.PrimaryKeyRelatedField(queryset=Patient.objects.all(), required=False)
    source = serializers.ChoiceField(choices=['WALK_IN', 'PHONE'], required=False)


class RescheduleAppointmentSerializer(serializers.Serializer):
    date = serializers.DateField()
    start_time = serializers.TimeField()


class ForgotPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField()


class SetPasswordSerializer(serializers.Serializer):
    uid = serializers.UUIDField()
    token = serializers.CharField()
    password = serializers.CharField(write_only=True)

    def validate_password(self, raw_password):
        return validate_password_strength(raw_password)


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField()


class AuditLogSerializer(serializers.ModelSerializer):
    actor_email = serializers.CharField(source='actor.email', read_only=True, default=None)

    class Meta:
        model = AuditLog
        fields = ['id', 'action', 'target_type', 'target_id', 'actor_email', 'hospital', 'timestamp']


class ReportPeriodSerializer(serializers.Serializer):
    start_date = serializers.DateField(required=False)
    end_date = serializers.DateField(required=False)

    def validate(self, attributes):
        end_date = attributes.get('end_date', timezone.localdate())
        start_date = attributes.get('start_date', end_date - timedelta(days=DEFAULT_REPORT_DAYS - 1))
        if start_date > end_date:
            raise serializers.ValidationError('start_date must not be after end_date.')
        if (end_date - start_date).days >= MAXIMUM_REPORT_DAYS:
            raise serializers.ValidationError(f'The period cannot exceed {MAXIMUM_REPORT_DAYS} days.')
        return {'start_date': start_date, 'end_date': end_date}
