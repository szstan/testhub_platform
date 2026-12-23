from rest_framework import generics, permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters
from django.db import models, transaction
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied
from drf_spectacular.utils import extend_schema
from apps.projects.access import user_can_write_project, writable_projects
from .models import Project, ProjectMember, ProjectEnvironment
from .serializers import ProjectSerializer, ProjectCreateSerializer, ProjectMemberSerializer, ProjectEnvironmentSerializer
from .openapi import (
    ProjectMemberAddRequestSchemaSerializer,
    ProjectMemberMutationResponseSchemaSerializer,
    ProjectMemberSummarySchemaSerializer,
    ProjectOptionSchemaSerializer,
)


def _can_manage_project(user, project):
    return bool(user.is_staff or user.is_superuser or project.owner_id == user.pk)


def accessible_projects(user):
    if user.is_staff or user.is_superuser:
        return Project.objects.all()
    return Project.objects.filter(
        models.Q(owner=user) | models.Q(members=user)
    ).distinct()

class ProjectListCreateView(generics.ListCreateAPIView):
    queryset = Project.objects.all()
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['status', 'owner']
    search_fields = ['name', 'description']
    ordering_fields = ['created_at', 'updated_at', 'name']
    ordering = ['-created_at']
    
    def get_serializer_class(self):
        if self.request.method == 'POST':
            return ProjectCreateSerializer
        return ProjectSerializer
    
    def get_queryset(self):
        return accessible_projects(self.request.user)

@extend_schema(responses=ProjectOptionSchemaSerializer(many=True))
@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def get_all_projects(request):
    """获取所有可读项目及当前用户的写入能力，供下拉选择使用。"""
    projects = accessible_projects(request.user)
    writable_ids = set(writable_projects(request.user, projects).values_list('pk', flat=True))
    rows = list(projects.values('id', 'name', 'description', 'status'))
    for row in rows:
        row['can_write'] = row['id'] in writable_ids
    return Response(rows)

class ProjectDetailView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Project.objects.all()
    serializer_class = ProjectSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return accessible_projects(self.request.user)

    def _require_manage_permission(self, instance):
        if not (
            self.request.user.is_staff
            or self.request.user.is_superuser
            or instance.owner_id == self.request.user.id
        ):
            raise PermissionDenied('只有项目负责人或管理员可以修改项目')

    def perform_update(self, serializer):
        self._require_manage_permission(serializer.instance)
        serializer.save()

    def perform_destroy(self, instance):
        self._require_manage_permission(instance)
        instance.delete()

@extend_schema(
    request=ProjectMemberAddRequestSchemaSerializer,
    responses={201: ProjectMemberSerializer},
)
@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
@transaction.atomic
def add_project_member(request, project_id):
    project = get_object_or_404(Project.objects.select_for_update(), pk=project_id)
    if not _can_manage_project(request.user, project):
        raise PermissionDenied('无权限添加成员')
    serializer = ProjectMemberSerializer(
        data=request.data, context={'request': request, 'project': project},
    )
    serializer.is_valid(raise_exception=True)
    serializer.save(project=project)
    return Response(serializer.data, status=status.HTTP_201_CREATED)

@extend_schema(responses=ProjectMemberSummarySchemaSerializer(many=True))
@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def get_project_members(request, project_id):
    """获取项目成员列表"""
    try:
        project = Project.objects.get(id=project_id)
        
        # 检查用户是否有权限查看项目成员
        if not (_can_manage_project(request.user, project) or
                ProjectMember.objects.filter(project=project, user=request.user).exists()):
            return Response({'error': '无权限查看项目成员'}, status=status.HTTP_403_FORBIDDEN)
        
        # 获取项目成员，包括项目所有者
        members = []
        
        # 添加项目所有者
        members.append({
            'id': project.owner.id,
            'username': project.owner.username,
            'email': project.owner.email,
            'first_name': project.owner.first_name,
            'last_name': project.owner.last_name,
            'role': 'owner'
        })
        
        # 添加项目成员
        project_members = ProjectMember.objects.filter(project=project).select_related('user')
        for member in project_members:
            members.append({
                'id': member.user.id,
                'username': member.user.username,
                'email': member.user.email,
                'first_name': member.user.first_name,
                'last_name': member.user.last_name,
                'role': member.role
            })
        
        return Response(members)
    except Project.DoesNotExist:
        return Response({'error': '项目不存在'}, status=status.HTTP_404_NOT_FOUND)

@extend_schema(responses={200: ProjectMemberMutationResponseSchemaSerializer})
@api_view(['DELETE'])
@permission_classes([permissions.IsAuthenticated])
@transaction.atomic
def remove_project_member(request, project_id, member_id):
    project = get_object_or_404(Project.objects.select_for_update(), pk=project_id)
    if not _can_manage_project(request.user, project):
        raise PermissionDenied('无权限删除成员')
    member = get_object_or_404(ProjectMember, pk=member_id, project=project)
    member.delete()
    return Response({'message': '成员删除成功'})

class ProjectEnvironmentListCreateView(generics.ListCreateAPIView):
    queryset = ProjectEnvironment.objects.none()
    serializer_class = ProjectEnvironmentSerializer
    permission_classes = [permissions.IsAuthenticated]
    
    def get_queryset(self):
        project = get_object_or_404(accessible_projects(self.request.user), pk=self.kwargs['project_id'])
        return ProjectEnvironment.objects.filter(project=project).order_by('pk')
    
    @transaction.atomic
    def perform_create(self, serializer):
        visible = get_object_or_404(accessible_projects(self.request.user), pk=self.kwargs['project_id'])
        project = get_object_or_404(Project.objects.select_for_update(), pk=visible.pk)
        if not user_can_write_project(self.request.user, project):
            raise PermissionDenied('没有权限修改该项目')
        if serializer.validated_data.get('is_default'):
            ProjectEnvironment.objects.filter(project=project, is_default=True).update(is_default=False)
        serializer.save(project=project)