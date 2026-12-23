from drf_spectacular.extensions import OpenApiAuthenticationExtension
from drf_spectacular.utils import PolymorphicProxySerializer, extend_schema_serializer
from rest_framework import serializers

from .serializers import UserCreateSerializer, UserSerializer


class CITokenAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = 'apps.users.authentication.CITokenAuthentication'
    name = 'ciTokenAuth'

    def get_security_requirement(self, auto_schema):
        request_path = auto_schema.path.rstrip('/') or '/'
        allowed_paths = (path.rstrip('/') for path in self.target.allowed_paths)
        if not any(
            request_path == path or request_path.startswith(f'{path}/')
            for path in allowed_paths
        ):
            return None
        return super().get_security_requirement(auto_schema)

    def get_security_definition(self, auto_schema):
        return {
            'type': 'http',
            'scheme': 'bearer',
            'bearerFormat': 'TestHub CI token',
        }


@extend_schema_serializer(component_name='UserSession')
class UserSessionSchemaSerializer(UserSerializer):
    """The flat user object returned by authenticated session endpoints."""

    is_admin = serializers.BooleanField(read_only=True)

    class Meta(UserSerializer.Meta):
        fields = [*UserSerializer.Meta.fields, 'is_admin']
        read_only_fields = fields


@extend_schema_serializer(component_name='UserLoginResponse')
class UserLoginResponseSchemaSerializer(serializers.Serializer):
    user = UserSessionSchemaSerializer(read_only=True)
    access = serializers.CharField(read_only=True)
    message = serializers.CharField(read_only=True)


@extend_schema_serializer(component_name='UserRegistrationRequest')
class UserRegistrationRequestSchemaSerializer(UserCreateSerializer):
    verify_code = serializers.CharField(required=False, max_length=6)
    verify_code_token = serializers.CharField(required=False, max_length=128)

    class Meta(UserCreateSerializer.Meta):
        fields = [*UserCreateSerializer.Meta.fields, 'verify_code', 'verify_code_token']


@extend_schema_serializer(component_name='UserRegistrationResponse')
class UserRegistrationResponseSchemaSerializer(serializers.Serializer):
    user = UserSessionSchemaSerializer(read_only=True)


@extend_schema_serializer(component_name='CookieRefreshRequest')
class CookieRefreshRequestSchemaSerializer(serializers.Serializer):
    refresh = serializers.CharField(required=False, allow_blank=True)


@extend_schema_serializer(component_name='AccessTokenResponse')
class AccessTokenResponseSchemaSerializer(serializers.Serializer):
    access = serializers.CharField(read_only=True)


@extend_schema_serializer(component_name='LogoutRequest')
class LogoutRequestSchemaSerializer(serializers.Serializer):
    refresh = serializers.CharField(required=False, allow_blank=True)


@extend_schema_serializer(component_name='LogoutResponse')
class LogoutResponseSchemaSerializer(serializers.Serializer):
    message = serializers.CharField(read_only=True)


@extend_schema_serializer(component_name='PasswordChangeResponse')
class PasswordChangeResponseSchemaSerializer(serializers.Serializer):
    detail = serializers.CharField(read_only=True)


@extend_schema_serializer(component_name='CaptchaResponse')
class CaptchaResponseSchemaSerializer(serializers.Serializer):
    token = serializers.CharField(read_only=True)
    image = serializers.CharField(read_only=True, help_text='PNG data URL encoded as base64.')


@extend_schema_serializer(component_name='SmsCodeRequest')
class SmsCodeRequestSchemaSerializer(serializers.Serializer):
    phone = serializers.RegexField(regex=r'^1[3-9]\d{9}$', min_length=11, max_length=11)
    captcha_token = serializers.CharField(min_length=1, max_length=128)
    captcha_code = serializers.CharField(min_length=1, max_length=16)
    mode = serializers.ChoiceField(
        choices=('register', 'login'), required=False, default='register',
    )


@extend_schema_serializer(component_name='SmsCodeResponse')
class SmsCodeResponseSchemaSerializer(serializers.Serializer):
    success = serializers.BooleanField(required=False)
    error = serializers.CharField(required=False)
    verify_code_token = serializers.CharField(required=False)
    message = serializers.CharField(required=False)


@extend_schema_serializer(component_name='SmsLoginRequest')
class SmsLoginRequestSchemaSerializer(serializers.Serializer):
    phone = serializers.RegexField(regex=r'^1[3-9]\d{9}$', min_length=11, max_length=11)
    verify_code = serializers.CharField(min_length=1, max_length=6)
    verify_code_token = serializers.CharField(min_length=1, max_length=128)


@extend_schema_serializer(component_name='WebsocketTicketRequest')
class WebsocketTicketRequestSchemaSerializer(serializers.Serializer):
    channel = serializers.ChoiceField(choices=('app-automation', 'perf-testing'))
    execution_id = serializers.RegexField(regex=r'^\d{1,19}$', min_length=1, max_length=19)


@extend_schema_serializer(component_name='WebsocketTicketResponse')
class WebsocketTicketResponseSchemaSerializer(serializers.Serializer):
    ticket = serializers.CharField(read_only=True)
    expires_in_seconds = serializers.IntegerField(read_only=True)
    path = serializers.CharField(read_only=True)


@extend_schema_serializer(component_name='ExchangeTokenRequest')
class ExchangeTokenRequestSchemaSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=('create', 'redeem'))
    code = serializers.CharField(required=False, allow_blank=True, max_length=128)


@extend_schema_serializer(component_name='ExchangeTokenCodeResponse')
class ExchangeTokenCodeResponseSchemaSerializer(serializers.Serializer):
    code = serializers.CharField(read_only=True)


@extend_schema_serializer(component_name='ExchangeTokenRedeemResponse')
class ExchangeTokenRedeemResponseSchemaSerializer(serializers.Serializer):
    access = serializers.CharField(read_only=True)
    user = UserSessionSchemaSerializer(read_only=True)


EXCHANGE_TOKEN_RESPONSE_SCHEMA = PolymorphicProxySerializer(
    component_name='ExchangeTokenResponse',
    serializers=[
        ExchangeTokenCodeResponseSchemaSerializer,
        ExchangeTokenRedeemResponseSchemaSerializer,
    ],
    resource_type_field_name=None,
    many=False,
)


@extend_schema_serializer(component_name='ApiErrorResponse')
class ApiErrorResponseSchemaSerializer(serializers.Serializer):
    error = serializers.CharField(required=False)
    detail = serializers.CharField(required=False)
    success = serializers.BooleanField(required=False)
