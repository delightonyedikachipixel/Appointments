from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import (
    AppointmentReportView,
    AppointmentViewSet,
    AuditLogViewSet,
    DepartmentViewSet,
    DoctorViewSet,
    ForgotPasswordView,
    HealthView,
    HospitalLookupView,
    HospitalViewSet,
    LoginView,
    LogoutView,
    MeView,
    MyScheduleView,
    PatientViewSet,
    ReceptionistViewSet,
    RegisterPatientView,
    ScheduleViewSet,
    SetPasswordView,
    SlotsView,
    StaffViewSet,
    TimeOffViewSet,
)

router = DefaultRouter()
router.register('hospitals', HospitalViewSet, basename='hospital')
router.register('departments', DepartmentViewSet, basename='department')
router.register('doctors', DoctorViewSet, basename='doctor')
router.register('receptionists', ReceptionistViewSet, basename='receptionist')
router.register('staff', StaffViewSet, basename='staff')
router.register('schedules', ScheduleViewSet, basename='schedule')
router.register('time-off', TimeOffViewSet, basename='time-off')
router.register('patients', PatientViewSet, basename='patient')
router.register('appointments', AppointmentViewSet, basename='appointment')
router.register('audit-logs', AuditLogViewSet, basename='audit-log')

urlpatterns = router.urls + [
    path('health/', HealthView.as_view()),
    path('lookup/', HospitalLookupView.as_view()),
    path('slots/', SlotsView.as_view()),
    path('my/schedule/', MyScheduleView.as_view()),
    path('reports/appointments/', AppointmentReportView.as_view()),
    path('auth/login/', LoginView.as_view()),
    path('auth/logout/', LogoutView.as_view()),
    path('auth/me/', MeView.as_view()),
    path('auth/register/', RegisterPatientView.as_view()),
    path('auth/forgot-password/', ForgotPasswordView.as_view()),
    path('auth/set-password/', SetPasswordView.as_view()),
]
