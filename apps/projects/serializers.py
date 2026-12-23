from rest_framework import serializers
from drf_spectacular.utils import extend_schema_field, extend_schema_serializer
from .models import Project, ProjectMember, ProjectEnvironment
from apps.users.serializers import UserDirectorySerializer
from apps.users.models import User
from .access import user_can_write_project

@extend_schema_serializer(component_name='VersionProjectSummary')
class ProjectSimpleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Project
        fields = ('id', 'name')

class ProjectEnvironmentSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProjectEnvironment
        fields = '__all__'
        read_only_fields = ['project']

class ProjectMemberSerializer(serializers.ModelSerializer):
    user = UserDirectorySerializer(read_only=True)
    user_id = serializers.PrimaryKeyRelatedField(
        source='user', queryset=User.objects.filter(is_active=True), write_only=True, required=False,
    )
    username = serializers.CharField(write_only=True, required=False, max_length=150)

    class Meta:
        model = ProjectMember
        fields = ['id', 'user', 'user_id', 'username', 'role', 'joined_at']
        read_only_fields = ['id', 'joined_at']

    def validate(self, attrs):
        username = attrs.pop('username', None)
        user = attrs.get('user')
        if username:
            selected = User.objects.filter(username=username, is_active=True).first()
            if selected is None:
                raise serializers.ValidationError({'username': '用户名不存在或用户已停用'})
            if user is not None and selected.pk != user.pk:
                raise serializers.ValidationError({'username': '用户名与用户编号不一致'})
            user = selected
        if user is None:
            raise serializers.ValidationError({'username': '请输入要添加的用户名'})
        if attrs.get('role') == 'owner':
            raise serializers.ValidationError({'role': '负责人由项目所有者字段确定，请选择其他成员角色'})
        project = self.context.get('project')
        if project is not None and (
            project.owner_id == user.pk
            or ProjectMember.objects.filter(project=project, user=user).exists()
        ):
            raise serializers.ValidationError({'username': '该用户已是项目负责人或成员'})
        attrs['user'] = user
        return attrs

class ProjectSerializer(serializers.ModelSerializer):
    owner = UserDirectorySerializer(read_only=True)
    members = ProjectMemberSerializer(source='projectmember_set', many=True, read_only=True)
    environments = ProjectEnvironmentSerializer(many=True, read_only=True)
    can_manage = serializers.SerializerMethodField()
    can_write = serializers.SerializerMethodField()
    
    class Meta:
        model = Project
        fields = ['id', 'name', 'description', 'status', 'owner', 'members', 
                 'environments', 'created_at', 'updated_at', 'can_manage', 'can_write']
        read_only_fields = ['id', 'created_at', 'updated_at']

    @extend_schema_field(serializers.BooleanField)
    def get_can_manage(self, obj):
        user = getattr(self.context.get('request'), 'user', None)
        return bool(user and user.is_authenticated and (
            user.is_staff or user.is_superuser or obj.owner_id == user.pk
        ))

    @extend_schema_field(serializers.BooleanField)
    def get_can_write(self, obj):
        return user_can_write_project(getattr(self.context.get('request'), 'user', None), obj)

class ProjectCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Project
        fields = ['name', 'description', 'status']
    
    def create(self, validated_data):
        validated_data['owner'] = self.context['request'].user
        return super().create(validated_data)