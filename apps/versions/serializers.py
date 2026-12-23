from django.db.models import Count, Q
from rest_framework import serializers
from drf_spectacular.utils import extend_schema_field, extend_schema_serializer
from .models import Version
from apps.users.serializers import UserDirectorySerializer
from apps.projects.models import Project
from apps.projects.access import writable_projects
from apps.projects.serializers import ProjectSimpleSerializer

class VersionSerializer(serializers.ModelSerializer):
    """版本序列化器"""
    created_by = UserDirectorySerializer(read_only=True)
    projects = serializers.SerializerMethodField()
    testcases_count = serializers.SerializerMethodField()
    can_write = serializers.SerializerMethodField()
    
    class Meta:
        model = Version
        fields = ['id', 'name', 'description', 'is_baseline', 'projects', 'created_by', 'created_at', 'testcases_count', 'can_write']
        read_only_fields = ['id', 'created_at', 'updated_at']
    
    def _visible_projects(self, obj):
        projects = obj.projects.all()
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if not user or not getattr(user, 'is_authenticated', False):
            return projects.none()
        if user.is_staff or user.is_superuser:
            return projects
        visible_ids = Project.objects.filter(
            Q(owner=user) | Q(members=user)
        ).values('pk')
        return projects.filter(pk__in=visible_ids).distinct()

    @extend_schema_field(ProjectSimpleSerializer(many=True))
    def get_projects(self, obj):
        return ProjectSimpleSerializer(
            self._visible_projects(obj), many=True, context=self.context,
        ).data

    @extend_schema_field(serializers.IntegerField)
    def get_testcases_count(self, obj):
        return obj.testcases.filter(
            project__in=self._visible_projects(obj).values('pk')
        ).count()

    @extend_schema_field(serializers.BooleanField)
    def get_can_write(self, obj):
        if hasattr(obj, '_can_write'):
            return obj._can_write

        request = self.context.get('request')
        user = getattr(request, 'user', None)
        projects = obj.projects.all()
        capabilities = projects.aggregate(
            total=Count('pk', distinct=True),
            writable=Count(
                'pk',
                filter=Q(pk__in=writable_projects(user).values('pk')),
                distinct=True,
            ),
        )
        return capabilities['total'] > 0 and capabilities['writable'] == capabilities['total']

class VersionCreateSerializer(serializers.ModelSerializer):
    """版本创建序列化器"""
    project_ids = serializers.ListField(child=serializers.IntegerField(), write_only=True)
    
    class Meta:
        model = Version
        fields = ['id', 'name', 'description', 'is_baseline', 'project_ids']
        read_only_fields = ['id']
    
    def validate_project_ids(self, value):
        from apps.projects.models import Project
        if not value:
            raise serializers.ValidationError("至少需要关联一个项目")
        
        if len(set(value)) != len(value):
            raise serializers.ValidationError('项目不能重复')

        # 检查所有项目是否存在
        existing_projects = Project.objects.filter(id__in=value)
        if existing_projects.count() != len(value):
            raise serializers.ValidationError("部分项目不存在")
        
        return value

    def create(self, validated_data):
        project_ids = validated_data.pop('project_ids')
        version = super().create(validated_data)
        version.projects.set(project_ids)
        return version

    def update(self, instance, validated_data):
        project_ids = validated_data.pop('project_ids', None)
        instance = super().update(instance, validated_data)
        if project_ids is not None:
            instance.projects.set(project_ids)
        return instance

class VersionUpdateSerializer(VersionSerializer):
    """Preserve the read DTO while accepting validated relation changes."""
    project_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1), write_only=True, required=False,
    )

    class Meta(VersionSerializer.Meta):
        fields = [*VersionSerializer.Meta.fields, 'project_ids']

    def validate_project_ids(self, value):
        return VersionCreateSerializer.validate_project_ids(self, value)

    def update(self, instance, validated_data):
        project_ids = validated_data.pop('project_ids', None)
        instance = super().update(instance, validated_data)
        if project_ids is not None:
            instance.projects.set(project_ids)
        return instance


@extend_schema_serializer(component_name='TestCaseVersionSummary')
class VersionSimpleSerializer(serializers.ModelSerializer):
    """版本简单序列化器，用于在测试用例中显示"""
    class Meta:
        model = Version
        fields = ['id', 'name', 'is_baseline']
