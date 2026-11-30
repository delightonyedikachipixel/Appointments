from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from .models import HospitalStatus


def reject_user_of_inactive_hospital(user):
    if user.hospital_id and user.hospital.status != HospitalStatus.ACTIVE:
        raise AuthenticationFailed('Your hospital is not active.', code='hospital_inactive')


class ActiveHospitalJWTAuthentication(JWTAuthentication):
    def get_user(self, validated_token):
        authenticated_user = super().get_user(validated_token)
        reject_user_of_inactive_hospital(authenticated_user)
        return authenticated_user


class HabsTokenObtainPairSerializer(TokenObtainPairSerializer):
    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token['role'] = user.role
        return token

    def validate(self, attributes):
        token_pair = super().validate(attributes)
        reject_user_of_inactive_hospital(self.user)
        return token_pair
