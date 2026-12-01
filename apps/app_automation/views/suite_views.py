# -*- coding: utf-8 -*-
"""APP测试套件管理视图"""
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.filters import SearchFilter
from django_filters.rest_framework import DjangoFilterBackend
import django_filters
from django.db import transaction
from django.db.models import Q
from apps.quality_intelligence.services.redaction import redact_text
import logging
import re

from ..models import AppTestSuite, AppTestSuiteCase, AppTestCase, AppDevice, AppTestExecution
from ..device_pool import DeviceLeaseError
from ..execution_admission import DeviceExecutionBusy
from ..execution_dispatch import (
    enqueue_app_task,
    execution_user_matches,
    new_execution_dispatch_id,
    prepare_execution_device,
)
from ..access import scope_project, scope_test_cases
from .test_case_views import AppPagination
from ..serializers import (
    AppTestSuiteSerializer,
    AppTestSuiteCreateSerializer,
    AppTestSuiteUpdateSerializer,
    AppTestSuiteCaseSerializer,
    AppTestExecutionSerializer,
    AppDeviceSerializer,
)

logger = logging.getLogger(__name__)


class SuiteStatusInFilter(django_filters.BaseInFilter, django_filters.CharFilter):
    pass


class AppTestSuiteFilter(django_filters.FilterSet):
    project = django_filters.NumberFilter(field_name='project_id')
    execution_status = django_filters.CharFilter(field_name='execution_status')
    execution_status__in = SuiteStatusInFilter(field_name='execution_status', lookup_expr='in')
    execution_result = django_filters.ChoiceFilter(
        choices=(('passed', 'Passed'), ('failed', 'Failed')),
        method='filter_execution_result',
    )

    class Meta:
        model = AppTestSuite
        fields = []

    def filter_execution_result(self, queryset, name, value):
        legacy_status = 'success' if value == 'passed' else 'failed'
        return queryset.filter(
            Q(execution_status='completed', execution_result=value)
            | (
                Q(execution_status=legacy_status)
                & (Q(execution_result__isnull=True) | Q(execution_result=''))
            )
        )


class AppTestSuiteViewSet(viewsets.ModelViewSet):
    """APP测试套件 ViewSet"""
    queryset = AppTestSuite.objects.all()
    permission_classes = [IsAuthenticated]
    pagination_class = AppPagination
    filter_backends = [DjangoFilterBackend, SearchFilter]
    filterset_class = AppTestSuiteFilter
    search_fields = ['name', 'description']

    def get_serializer_class(self):
        if self.action == 'create':
            return AppTestSuiteCreateSerializer
        elif self.action in ['update', 'partial_update']:
            return AppTestSuiteUpdateSerializer
        return AppTestSuiteSerializer

    def get_queryset(self):
        return scope_project(super().get_queryset(), self.request.user, 'project')

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    # ---------- 用例管理 ----------

    @action(detail=True, methods=['get'])
    def test_cases(self, request, pk=None):
        """获取套件中的所有用例（按顺序）"""
        suite = self.get_object()
        cases = suite.suite_cases.select_related('test_case', 'test_case__app_package').all()
        serializer = AppTestSuiteCaseSerializer(cases, many=True)
        return Response({'success': True, 'data': serializer.data})

    @action(detail=True, methods=['post'])
    def add_test_case(self, request, pk=None):
        """向套件添加用例"""
        suite = self.get_object()
        test_case_id = request.data.get('test_case_id')
        order = request.data.get('order')

        if not test_case_id:
            return Response({'success': False, 'message': '请提供 test_case_id'},
                            status=status.HTTP_400_BAD_REQUEST)

        if not scope_test_cases(
                AppTestCase.objects.filter(pk=test_case_id, project_id=suite.project_id), request.user).exists():
            return Response({'success': False, 'message': '无权使用该测试用例'},
                            status=status.HTTP_403_FORBIDDEN)

        # 默认排在最后
        if order is None:
            max_order = suite.suite_cases.order_by('-order').values_list('order', flat=True).first()
            order = (max_order or 0) + 1

        try:
            sc = AppTestSuiteCase.objects.create(
                test_suite=suite,
                test_case_id=test_case_id,
                order=order
            )
            serializer = AppTestSuiteCaseSerializer(sc)
            return Response({'success': True, 'data': serializer.data},
                            status=status.HTTP_201_CREATED)
        except Exception as e:
            return Response({'success': False, 'message': str(e)},
                            status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'])
    def add_test_cases(self, request, pk=None):
        """批量添加用例到套件"""
        suite = self.get_object()
        test_case_ids = request.data.get('test_case_ids', [])

        if not test_case_ids:
            return Response({'success': False, 'message': '请提供 test_case_ids'},
                            status=status.HTTP_400_BAD_REQUEST)

        allowed_ids = set(scope_test_cases(
            AppTestCase.objects.filter(id__in=test_case_ids, project_id=suite.project_id), request.user
        ).values_list('id', flat=True))
        if any(tc_id not in allowed_ids for tc_id in test_case_ids):
            return Response({'success': False, 'message': '包含无权使用的测试用例'},
                            status=status.HTTP_403_FORBIDDEN)

        max_order = suite.suite_cases.order_by('-order').values_list('order', flat=True).first()
        current_order = (max_order or 0) + 1

        # 排除已存在的
        existing_ids = set(suite.suite_cases.values_list('test_case_id', flat=True))
        added = 0
        for tc_id in test_case_ids:
            if tc_id not in existing_ids:
                AppTestSuiteCase.objects.create(
                    test_suite=suite,
                    test_case_id=tc_id,
                    order=current_order
                )
                current_order += 1
                added += 1

        return Response({
            'success': True,
            'message': f'成功添加 {added} 个用例',
            'added': added
        })

    @action(detail=True, methods=['post'])
    def remove_test_case(self, request, pk=None):
        """从套件移除用例"""
        suite = self.get_object()
        test_case_id = request.data.get('test_case_id')

        try:
            sc = AppTestSuiteCase.objects.get(
                test_suite=suite, test_case_id=test_case_id
            )
            sc.delete()
            return Response({'success': True, 'message': '已移除'})
        except AppTestSuiteCase.DoesNotExist:
            return Response({'success': False, 'message': '用例不在该套件中'},
                            status=status.HTTP_404_NOT_FOUND)

    @action(detail=True, methods=['post'])
    def update_test_case_order(self, request, pk=None):
        """更新套件中用例的顺序"""
        suite = self.get_object()
        test_case_orders = request.data.get('test_case_orders', [])

        try:
            for item in test_case_orders:
                AppTestSuiteCase.objects.filter(
                    test_suite=suite,
                    test_case_id=item['test_case_id']
                ).update(order=item['order'])
            return Response({'success': True, 'message': '顺序更新成功'})
        except Exception as e:
            return Response({'success': False, 'message': str(e)},
                            status=status.HTTP_400_BAD_REQUEST)

    # ---------- 套件执行 ----------

    @action(detail=True, methods=['post'])
    def run(self, request, pk=None):
        """执行测试套件（顺序执行所有用例）"""
        suite = self.get_object()
        if not execution_user_matches(request.user, request.data.get('expected_user_id')):
            return Response({'success': False, 'message': '登录用户已变化，请重新操作'},
                            status=status.HTTP_403_FORBIDDEN)
        device_id = request.data.get('device_id')
        package_name = request.data.get('package_name') or ''
        auto_lock = request.data.get('auto_lock', False)

        if not isinstance(auto_lock, bool):
            return Response({'success': False, 'message': 'auto_lock 必须为布尔值'},
                            status=status.HTTP_400_BAD_REQUEST)
        if not device_id:
            return Response({'success': False, 'message': '请选择执行设备'},
                            status=status.HTTP_400_BAD_REQUEST)
        if package_name and not re.fullmatch(
            r'[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+', str(package_name)
        ):
            return Response({'success': False, 'message': '非法 Android package name'},
                            status=status.HTTP_400_BAD_REQUEST)

        suite_cases = list(
            suite.suite_cases.select_related('test_case', 'test_case__app_package').all()
        )
        if not suite_cases:
            return Response({'success': False, 'message': '该套件未包含任何测试用例'},
                            status=status.HTTP_400_BAD_REQUEST)
        case_ids = [item.test_case_id for item in suite_cases]
        accessible_ids = set(scope_test_cases(
            AppTestCase.objects.filter(pk__in=case_ids), request.user
        ).values_list('pk', flat=True))
        if any(case_id not in accessible_ids for case_id in case_ids):
            return Response({'success': False, 'message': '测试套件包含无权使用的测试用例'},
                            status=status.HTTP_403_FORBIDDEN)
        if any(
            item.test_case.project_id is not None
            and item.test_case.project_id != suite.project_id
            for item in suite_cases
        ):
            return Response(
                {'success': False, 'message': '测试套件包含其他项目的测试用例'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        executions = []
        acquired_lease = False
        try:
            with transaction.atomic():
                device = AppDevice.objects.select_for_update().get(device_id=device_id)
                device, lease_generation, acquired_lease = prepare_execution_device(
                    device,
                    request.user,
                    lease_token=request.data.get('lease_token') or '',
                    auto_lock=auto_lock,
                )
                dispatch_id = new_execution_dispatch_id()
                executions = [
                    AppTestExecution.objects.create(
                        test_case=item.test_case,
                        test_suite=suite,
                        device=device,
                        user=request.user,
                        status='pending',
                        task_id=dispatch_id,
                        device_lease_generation=lease_generation,
                        release_device_lease_on_stop=acquired_lease,
                    )
                    for item in suite_cases
                ]
                suite.execution_status = 'running'
                suite.save(update_fields=['execution_status'])
        except AppDevice.DoesNotExist:
            return Response({'success': False, 'message': '设备不存在'},
                            status=status.HTTP_404_NOT_FOUND)
        except DeviceExecutionBusy as exc:
            return Response({'success': False, 'message': str(exc)},
                            status=status.HTTP_409_CONFLICT)
        except PermissionError as exc:
            return Response({'success': False, 'message': str(exc)},
                            status=status.HTTP_403_FORBIDDEN)
        except DeviceLeaseError as exc:
            return Response({'success': False, 'message': str(exc)},
                            status=status.HTTP_403_FORBIDDEN)

        from ..tasks import execute_app_suite_task, settle_undispatched_app_executions
        execution_ids = [execution.pk for execution in executions]
        try:
            enqueue_app_task(
                execute_app_suite_task,
                dispatch_id=dispatch_id,
                kwargs={
                    'suite_id': suite.pk,
                    'execution_ids': execution_ids,
                    'package_name': package_name,
                    'lease_generation': lease_generation,
                    'release_device_lease': acquired_lease,
                    'dispatch_id': dispatch_id,
                },
            )
        except Exception as exc:
            message = '无法提交执行任务，请检查任务队列'
            settle_undispatched_app_executions(
                execution_ids,
                message,
                suite_id=suite.pk,
                device_id=device.pk,
                lease_owner=request.user if acquired_lease else None,
                lease_generation=lease_generation,
                release_device_lease=acquired_lease,
            )
            logger.error('执行套件派发失败: %s', redact_text(str(exc), max_length=500))
            return Response({'success': False, 'message': message},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        device.refresh_from_db()
        logger.info('测试套件已提交执行: suite=%s cases=%s task_id=%s',
                    suite.name, len(executions), dispatch_id)
        return Response({
            'success': True,
            'message': f'测试套件已提交执行，共 {len(executions)} 个用例',
            'data': {
                'suite_id': suite.pk,
                'task_id': dispatch_id,
                'execution_ids': execution_ids,
                'test_case_count': len(executions),
            },
            'device': AppDeviceSerializer(device).data,
        })

    @action(detail=True, methods=['get'])
    def executions(self, request, pk=None):
        """获取套件的执行历史"""
        suite = self.get_object()
        execs = AppTestExecution.objects.filter(test_suite=suite).order_by('-created_at')[:50]
        serializer = AppTestExecutionSerializer(
            execs,
            many=True,
            context=self.get_serializer_context(),
        )
        return Response({'success': True, 'data': serializer.data})
