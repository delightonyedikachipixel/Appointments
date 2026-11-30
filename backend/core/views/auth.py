from django.contrib.auth.tokens import default_token_generator
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from ..authentication import HabsTokenObtainPairSerializer
from ..models import User
from ..notifications import send_password_link
from ..serializers import (
    ForgotPasswordSerializer,
    LogoutSerializer,
    RegisterPatientSerializer,
    SetPasswordSerializer,
    UserSerializer,
)
from ..services import provision_patient
from .common import with_debug_password_link


class LoginView(TokenObtainPairView):
    serializer_class = HabsTokenObtainPairSerializer
    throttle_scope = 'login'


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            refresh_token = RefreshToken(serializer.validated_data['refresh'])
            if str(refresh_token['user_id']) != str(request.user.pk):
                raise TokenError('Token does not belong to this user.')
            refresh_token.blacklist()
        except TokenError:
            return Response({'detail': 'Invalid or expired token.'}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        profile = dict(UserSerializer(user).data)
        profile['hospital_name'] = user.hospital.name if user.hospital_id else None
        profile['doctor_id'] = getattr(getattr(user, 'doctor_profile', None), 'id', None)
        profile['patient_id'] = getattr(getattr(user, 'patient_profile', None), 'id', None)
        return Response(profile)


class RegisterPatientView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = 'public_signup'

    def post(self, request):
        serializer = RegisterPatientSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if not serializer.validated_data.get('password'):
            return Response({'password': ['This field is required.']}, status=status.HTTP_400_BAD_REQUEST)
        patient, _ = provision_patient(serializer.validated_data)
        return Response(UserSerializer(patient.user).data, status=status.HTTP_201_CREATED)


class ForgotPasswordView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = 'login'

    def post(self, request):
        serializer = ForgotPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = User.objects.filter(email__iexact=serializer.validated_data['email'], is_active=True).first()
        password_link = send_password_link(user, 'HABS password reset.') if user else None
        response_body = {'detail': 'If that account exists, a link was sent by SMS.'}
        return Response(with_debug_password_link(response_body, password_link))


class SetPasswordView(APIView):
    permission_classes = [AllowAny]
    throttle_scope = 'login'

    def post(self, request):
        serializer = SetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated_data = serializer.validated_data
        user = User.objects.filter(pk=validated_data['uid'], is_active=True).first()
        if not user or not default_token_generator.check_token(user, validated_data['token']):
            return Response({'detail': 'This link is invalid or has expired.'}, status=status.HTTP_400_BAD_REQUEST)
        user.set_password(validated_data['password'])
        user.save()
        return Response({'detail': 'Password set. You can now log in.'})
