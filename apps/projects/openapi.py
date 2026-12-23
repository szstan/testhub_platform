from drf_spectacular.utils import extend_schema_serializer
from rest_framework import serializers

from .models import Project, ProjectMember


@extend_schema_serializer(component_name='ProjectOption')
class ProjectOptionSchemaSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(max_length=200, read_only=True)
    description = serializers.CharField(allow_blank=True, read_only=True)
    status = serializers.ChoiceField(choices=Project.STATUS_CHOICES, read_only=True)
    can_write = serializers.BooleanField(read_only=True)


@extend_schema_serializer(component_name='UserProjectOption')
class UserProjectOptionSchemaSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(max_length=200, read_only=True)
    status = serializers.ChoiceField(choices=Project.STATUS_CHOICES, read_only=True)


@extend_schema_serializer(component_name='ProjectMemberSummary')
class ProjectMemberSummarySchemaSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    username = serializers.CharField(max_length=150, read_only=True)
    email = serializers.EmailField(allow_blank=True, read_only=True)
    first_name = serializers.CharField(max_length=150, allow_blank=True, read_only=True)
    last_name = serializers.CharField(max_length=150, allow_blank=True, read_only=True)
    role = serializers.ChoiceField(choices=ProjectMember.ROLE_CHOICES, read_only=True)


@extend_schema_serializer(component_name='ProjectMemberAddRequest')
class ProjectMemberAddRequestSchemaSerializer(serializers.Serializer):
    """Supply an active user's id, username, or both matching identifiers."""

    user_id = serializers.IntegerField(required=False, min_value=1)
    username = serializers.CharField(required=False, max_length=150)
    role = serializers.ChoiceField(
        choices=[choice for choice in ProjectMember.ROLE_CHOICES if choice[0] != 'owner'],
        required=False,
        default='tester',
    )

    def validate(self, attrs):
        if not attrs.get('user_id') and not attrs.get('username'):
            raise serializers.ValidationError('Provide user_id or username.')
        return attrs


@extend_schema_serializer(component_name='UserProjectListResponse')
class UserProjectListResponseSchemaSerializer(serializers.Serializer):
    results = UserProjectOptionSchemaSerializer(many=True, read_only=True)


@extend_schema_serializer(component_name='ProjectMemberMutationResponse')
class ProjectMemberMutationResponseSchemaSerializer(serializers.Serializer):
    message = serializers.CharField(read_only=True)
