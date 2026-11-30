from rest_framework.permissions import BasePermission

from .models import STAFF_ROLES, HospitalStatus, UserRole

FRONT_DESK_ROLES = (UserRole.RECEPTIONIST, UserRole.HOSPITAL_ADMIN)


class RolePermission(BasePermission):
    allowed_roles = ()

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated and user.role in self.allowed_roles):
            return False
        if user.role in STAFF_ROLES:
            return bool(user.hospital_id and user.hospital.status == HospitalStatus.ACTIVE)
        return True


class IsSuperAdmin(RolePermission):
    allowed_roles = (UserRole.SUPER_ADMIN,)


class IsHospitalAdmin(RolePermission):
    allowed_roles = (UserRole.HOSPITAL_ADMIN,)


class IsFrontDesk(RolePermission):
    allowed_roles = FRONT_DESK_ROLES


class IsDoctor(RolePermission):
    allowed_roles = (UserRole.DOCTOR,)


class IsPatient(RolePermission):
    allowed_roles = (UserRole.PATIENT,)


class IsPatientOrFrontDesk(RolePermission):
    allowed_roles = (UserRole.PATIENT,) + FRONT_DESK_ROLES


class IsFrontDeskOrDoctor(RolePermission):
    allowed_roles = FRONT_DESK_ROLES + (UserRole.DOCTOR,)
