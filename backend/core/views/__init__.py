from .appointments import AppointmentViewSet
from .auth import ForgotPasswordView, LoginView, LogoutView, MeView, RegisterPatientView, SetPasswordView
from .hospitals import HospitalLookupView, HospitalViewSet
from .patients import PatientViewSet
from .reports import AppointmentReportView
from .scheduling import MyScheduleView, ScheduleViewSet, SlotsView, TimeOffViewSet
from .staff import DepartmentViewSet, DoctorViewSet, ReceptionistViewSet, StaffViewSet
from .system import AuditLogViewSet, HealthView
