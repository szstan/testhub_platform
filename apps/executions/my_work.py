"""Small, permission-scoped homepage counts. This is not an execution or approval API."""
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.defects.models import Defect
from apps.projects.models import Project, ProjectMember
from apps.reviews.models import TestCaseReview
from apps.users.permissions import CIServiceTokenPermission
from .models import ExecutionJob, TestPlan
from .serializers import accessible_execution_projects


class MyWorkView(APIView):
    permission_classes = [IsAuthenticated, CIServiceTokenPermission]

    @extend_schema(responses=inline_serializer('WorkInbox', fields={
        'actor': serializers.IntegerField(),
        'cards': inline_serializer('WorkInboxCard', many=True, fields={
            'key': serializers.CharField(), 'count': serializers.IntegerField(min_value=0),
        }),
    }))
    def get(self, request):
        user = request.user
        projects = accessible_execution_projects(user).order_by()
        excluded = Project.objects.exclude(pk__in=projects.values('pk'))
        # A membership in just one project must not expose a mixed-project item.
        reviews = TestCaseReview.objects.filter(
            projects__in=projects, status__in=['pending', 'in_progress'],
            reviewassignment__reviewer=user, reviewassignment__status='pending',
        ).exclude(projects__in=excluded).distinct()
        plans = TestPlan.objects.filter(
            projects__in=projects, is_active=True, assignees=user,
        ).exclude(projects__in=excluded).distinct()
        defects = Defect.objects.filter(project__in=projects)
        jobs = ExecutionJob.objects.filter(project__in=projects)
        since = timezone.now() - timedelta(days=7)
        cards = []

        def add(key, queryset):
            cards.append({'key': key, 'count': queryset.count()})

        add('plans', plans)
        add('reviews', reviews)
        add('assigned', defects.filter(assignee=user, status__in=['new', 'assigned', 'in_progress', 'reopened']))
        add('verify', defects.filter(reporter=user, status='resolved'))
        add('failed', jobs.filter(status__in=['blocked', 'failed'], created_at__gte=since))
        admin = user.is_staff or user.is_superuser
        if admin:
            managed = projects
        else:
            manager_ids = ProjectMember.objects.filter(user=user, role__in=['admin', 'owner']).values('project_id')
            managed = projects.filter(Q(owner=user) | Q(pk__in=manager_ids))
        if managed.exists():
            add('severe', defects.filter(project__in=managed, severity__in=['critical', 'blocker']).exclude(
                status__in=['closed', 'verified', 'rejected'],
            ))
            add('unassigned', defects.filter(project__in=managed, assignee=None, status__in=['new', 'reopened']))
        if admin:
            add('queued', jobs.filter(status='queued'))
        response = Response({'actor': user.pk, 'cards': cards})
        response['Cache-Control'] = 'private, no-store'
        return response
