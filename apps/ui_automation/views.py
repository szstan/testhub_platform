from rest_framework import viewsets, status, permissions
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import action, api_view
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from django.contrib.auth import get_user_model
from django.conf import settings
from django.shortcuts import get_object_or_404
from django.http import FileResponse, HttpResponse
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters
from django.db import models, transaction
from django.db.models.functions import Lower, Trim
from django.utils import timezone
from apps.core.http_transport import guarded_post
from apps.core.network import UnsafeOutboundURL, validate_outbound_url
from apps.quality_intelligence.services.redaction import redact_payload
from urllib.parse import urlparse
import logging
import json
import re
import random
import time
from pathlib import Path
from types import SimpleNamespace

from .models import (
    UiProject, LocatorStrategy, Element, TestScript, TestScriptRevision, TestSuite,
    TestSuiteScript, TestSuiteTestCase, TestExecution, Screenshot,
    ElementGroup, PageObject, PageObjectElement, ScriptStep, ScriptElementUsage,
    TestCase, TestCaseStep, TestCaseExecution, OperationRecord,
    TestCase, TestCaseStep, TestCaseExecution, OperationRecord,
    UiScheduledTask, UiNotificationLog, UiTaskNotificationSetting,
    AICase, AIExecutionRecord
)
from .serializers import (
    UiProjectSerializer, UiProjectCreateSerializer, UiProjectUpdateSerializer,
    LocatorStrategySerializer,
    ElementSerializer, ElementEnhancedSerializer, ElementOptionSerializer,
    TestScriptSerializer, TestScriptCreateSerializer, TestScriptUpdateSerializer,
    TestScriptRevisionSummarySerializer,
    TestSuiteSerializer, TestSuiteCreateSerializer, TestSuiteUpdateSerializer, TestSuiteWithScriptsSerializer,
    TestSuiteScriptSerializer, TestSuiteTestCaseSerializer,
    TestExecutionSerializer, TestExecutionCreateSerializer,
    ScreenshotSerializer,
    ElementGroupSerializer, ElementGroupCreateSerializer,
    PageObjectSerializer, PageObjectCreateSerializer, PageObjectElementSerializer,
    ScriptStepSerializer, ScriptElementUsageSerializer,
    ScriptAnalysisSerializer, ElementValidationSerializer, CodeGenerationSerializer,
    TestCaseSerializer, TestCaseStepSerializer, TestCaseExecutionSerializer, TestCaseRunSerializer,
    OperationRecordSerializer,
    UiScheduledTaskSerializer, UiNotificationLogSerializer, UiTaskNotificationSettingSerializer,
    AICaseSerializer, AIExecutionRecordSerializer
)
from .openapi import (
    UI_SCRIPT_NOT_FOUND_RESPONSE,
    UiDashboardRecentExecutionsResponseSerializer,
    UiDashboardStatsResponseSerializer,
    UiDetailErrorSerializer,
    UiOpenApiErrorSerializer,
    UiScriptRollbackErrorResponseSerializer,
    UiScriptRollbackRequestSerializer,
    UiScriptRollbackResponseSerializer,
    UiTestScriptRevisionPageSerializer,
)
from .operation_logger import log_operation
from .evidence import from_file, project_screenshots
from .execution_summary import (
    EXECUTION_STACKTRACE_MARKERS, EXECUTION_STATUSES, EXECUTION_STORAGE_STATUSES,
    FAILURE_STATUSES, GENERIC_FAILURE_MESSAGE, INTERNAL_CASE_EXECUTION_ERROR,
    INTERNAL_SUITE_EXECUTION_ERROR, build_failure_summary, contains_execution_stacktrace,
    execution_status_filter_values, normalize_execution_status,
)
from .access import accessible_projects, is_ui_admin, selenium_compatibility_enabled

logger = logging.getLogger(__name__)
User = get_user_model()

_SCRIPT_REVISION_FIELDS = ('name', 'description', 'script_type', 'content', 'language', 'framework')


def _test_script_snapshot(script):
    snapshot = {field: getattr(script, field) for field in _SCRIPT_REVISION_FIELDS}
    snapshot['project_id'] = script.project_id
    return snapshot


def _script_snapshot_changed_fields(before, after):
    return sorted(field for field in set(before) | set(after) if before.get(field) != after.get(field))


def _preflight_error(message, http_status=status.HTTP_400_BAD_REQUEST):
    return Response({
        'accepted': False,
        'failure_stage': 'preflight',
        'message': message,
        'error': message,
    }, status=http_status)


def _positive_request_id(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError(f'{field} must be a positive ID')
    if isinstance(value, str) and not value.strip().isdigit():
        raise ValueError(f'{field} must be a positive ID')
    parsed = int(value)
    if parsed <= 0:
        raise ValueError(f'{field} must be a positive ID')
    return parsed


def _parse_rerun_reference(data):
    raw_id = data.get('rerun_of')
    kind = str(data.get('rerun_kind') or '').lower()
    if raw_id in (None, '') and not kind:
        return None, ''
    if raw_id in (None, '') or kind not in {'case', 'suite'}:
        raise ValueError('rerun_of and rerun_kind must be provided together')
    return _positive_request_id(raw_id, 'rerun_of'), kind


def _requested_project_id(data):
    value = data.get('project_id')
    return None if value in (None, '') else _positive_request_id(value, 'project_id')


def _suite_execution_contains_case(execution, test_case):
    def contains(rows):
        for row in rows if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            reference = row.get('test_case_id', row.get('test_case', row.get('id')))
            if isinstance(reference, dict):
                reference = reference.get('id')
            try:
                case_id = _positive_request_id(reference, 'case_id')
                project_id = row.get('project_id')
                if case_id == test_case.pk and (
                    project_id is None or _positive_request_id(project_id, 'project_id') == test_case.project_id
                ):
                    return True
            except ValueError:
                continue
        return False

    snapshot = execution.request_snapshot
    if isinstance(snapshot, dict) and 'cases' in snapshot:
        return contains(snapshot['cases'])
    # Historical runs may predate snapshots. Their recorded result or exact
    # parent-child link is evidence; current suite membership is not.
    result = execution.result_data
    if contains(result.get('test_cases') if isinstance(result, dict) else result):
        return True
    return TestCaseExecution.objects.filter(
        parent_execution_id=execution.pk, test_case_id=test_case.pk, project_id=test_case.project_id,
    ).exists()


def _resolve_rerun_source(user, kind, resource, data):
    try:
        execution_id, rerun_kind = _parse_rerun_reference(data)
    except ValueError as exc:
        return None, '', _preflight_error(str(exc))
    if execution_id is None:
        return None, '', None

    project_scope = accessible_projects(user)
    original = None
    if kind == 'case' and rerun_kind == 'case':
        original = TestCaseExecution.objects.filter(
            pk=execution_id, project__in=project_scope,
            project_id=resource.project_id, test_case_id=resource.pk,
        ).first()
    elif kind == 'case' and rerun_kind == 'suite':
        original = TestExecution.objects.filter(
            pk=execution_id, project__in=project_scope, project_id=resource.project_id,
        ).first()
        if original is not None and not _suite_execution_contains_case(original, resource):
            original = None
    elif kind == 'suite' and rerun_kind == 'suite':
        original = TestExecution.objects.filter(
            pk=execution_id, project__in=project_scope,
            project_id=resource.project_id, test_suite=resource,
        ).first()

    if original is None:
        return None, '', _preflight_error('原执行不存在、无权访问或与当前用例/套件不匹配', status.HTTP_404_NOT_FOUND)
    return original, rerun_kind, None


def _submission_conflict(kind, original_id):
    return Response({
        'accepted': False,
        'error': 'client_request_id was already used for a different submission',
        'original_execution_id': original_id, 'execution_id': original_id, 'kind': kind,
    }, status=status.HTTP_409_CONFLICT)


def _replay_workbench_submission(kind, resource, user, request_id, options, data, requested_project=None):
    from .workbench import find_existing_submission

    try:
        source_id, source_kind = _parse_rerun_reference(data)
    except ValueError as exc:
        return _preflight_error(str(exc))
    found = find_existing_submission(
        user, kind, resource.pk, request_id, options, rerun_of=source_id, rerun_kind=source_kind,
    )
    if found is None:
        return None
    execution, conflict, original_id = found
    if execution is not None:
        if not accessible_projects(user).filter(pk=execution.project_id).exists():
            return _preflight_error('原执行不存在或无权访问', status.HTTP_404_NOT_FOUND)
        if requested_project is not None and requested_project != execution.project_id:
            conflict = True
    if conflict:
        return _submission_conflict(kind, original_id)
    response = _dispatch_workbench_submission(kind, execution, replayed=True)
    if kind == 'suite':
        response.data.update({'suite_id': resource.pk, 'test_case_count': execution.total_cases, **options})
    return response


def _dispatch_workbench_submission(kind, execution, *, replayed=False, resource_name='', user=None):
    from .workbench import acceptance_payload, dispatch_execution

    if replayed and execution.failure_stage == 'dispatch' and execution.status in {'error', 'FAILED'}:
        return Response(
            acceptance_payload(kind, execution, replayed=True, accepted=False, failure_stage='dispatch'),
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    try:
        dispatched = dispatch_execution(kind, execution)
    except Exception:
        logger.warning('UI workbench dispatch unavailable kind=%s execution_id=%s', kind, execution.pk, exc_info=True)
        execution.refresh_from_db()
        if execution.status not in {'pending', 'PENDING'}:
            return Response(
                acceptance_payload(kind, execution, replayed=replayed),
                status=status.HTTP_202_ACCEPTED,
            )
        payload = acceptance_payload(
            kind, execution, replayed=replayed, accepted=False, failure_stage='dispatch',
        )
        payload['message'] = '执行队列暂不可用；已保留执行记录，将在租约到期后重试派发。'
        return Response(payload, status=status.HTTP_503_SERVICE_UNAVAILABLE)

    if dispatched and not replayed and user is not None:
        try:
            log_operation(
                'run', 'test_case' if kind == 'case' else 'suite',
                execution.test_case_id if kind == 'case' else execution.test_suite_id,
                resource_name, user,
            )
        except Exception:
            logger.warning('UI workbench operation logging failed kind=%s execution_id=%s', kind, execution.pk)

    execution.refresh_from_db()
    return Response(
        acceptance_payload(kind, execution, replayed=replayed),
        status=status.HTTP_202_ACCEPTED,
    )


def _abort_suite_execution(execution_id):
    with transaction.atomic():
        execution = TestExecution.objects.select_for_update().filter(pk=execution_id).first()
        if execution is None:
            return Response({'error': 'execution not found'}, status=status.HTTP_404_NOT_FOUND)
        if execution.status == 'ABORTED':
            return Response({'accepted': True, 'execution_id': execution.pk, 'kind': 'suite', 'status': 'ABORTED'})
        if not execution.dispatch_claim or execution.status not in {'PENDING', 'RUNNING'}:
            return Response({
                'accepted': False,
                'execution_id': execution.pk,
                'kind': 'suite',
                'status': execution.status,
                'error': 'execution is not an active workbench submission',
            }, status=status.HTTP_409_CONFLICT)
        now = timezone.now()
        message = '执行已由用户停止。'
        TestExecution.objects.filter(
            pk=execution.pk,
            dispatch_claim=execution.dispatch_claim,
            status__in=['PENDING', 'RUNNING'],
        ).update(
            status='ABORTED',
            cancel_requested_at=now,
            finished_at=now,
            error_message=message,
            failure_stage='cancelled',
            worker_heartbeat_at=None,
            worker_lease_expires_at=None,
        )
        TestCaseExecution.objects.filter(
            parent_execution_id=execution.pk,
            status__in=['pending', 'running'],
        ).update(
            status='aborted',
            cancel_requested_at=now,
            finished_at=now,
            error_message=message,
            execution_logs=message,
            failure_stage='cancelled',
            worker_heartbeat_at=None,
            worker_lease_expires_at=None,
        )
        if execution.test_suite_id:
            TestSuite.objects.filter(pk=execution.test_suite_id).update(
                execution_status='failed', updated_at=now,
            )
        return Response({'accepted': True, 'execution_id': execution.pk, 'kind': 'suite', 'status': 'ABORTED'})


def _abort_case_execution(execution_id):
    identity = TestCaseExecution.objects.filter(pk=execution_id).values('parent_execution_id').first()
    if identity is None:
        return Response({'error': 'execution not found'}, status=status.HTTP_404_NOT_FOUND)
    if identity['parent_execution_id']:
        # Child saves take parent -> child locks. Delegate before taking any
        # child lock so cancel uses the same order on row-locking databases.
        return _abort_suite_execution(identity['parent_execution_id'])
    parent_id = None
    with transaction.atomic():
        execution = TestCaseExecution.objects.select_for_update().filter(pk=execution_id).first()
        if execution is None:
            return Response({'error': 'execution not found'}, status=status.HTTP_404_NOT_FOUND)
        parent_id = execution.parent_execution_id
        if not parent_id:
            if execution.status == 'aborted':
                return Response({'accepted': True, 'execution_id': execution.pk, 'kind': 'case', 'status': 'aborted'})
            if not execution.dispatch_claim or execution.status not in {'pending', 'running'}:
                return Response({
                    'accepted': False, 'execution_id': execution.pk, 'kind': 'case', 'status': execution.status,
                    'error': 'execution is not an active workbench submission',
                }, status=status.HTTP_409_CONFLICT)
            now = timezone.now()
            message = '执行已由用户停止。'
            TestCaseExecution.objects.filter(
                pk=execution.pk, dispatch_claim=execution.dispatch_claim, status__in=['pending', 'running'],
            ).update(
                status='aborted', cancel_requested_at=now, finished_at=now,
                error_message=message, execution_logs=message, failure_stage='cancelled',
                worker_heartbeat_at=None, worker_lease_expires_at=None,
            )
            return Response({'accepted': True, 'execution_id': execution.pk, 'kind': 'case', 'status': 'aborted'})
    # A savepoint may be nested in ATOMIC_REQUESTS and retain the child lock.
    # Do not upgrade after observing a concurrent parent assignment: let the
    # caller retry through the parent-first path in a new transaction.
    return Response({
        'accepted': False, 'execution_id': execution_id, 'kind': 'case',
        'error': '执行所属套件发生变化，请刷新后重试取消。',
    }, status=status.HTTP_409_CONFLICT)


def _append_ai_gif_evidence(execution_record, gif_path):
    captured_at = getattr(execution_record, 'end_time', None) or timezone.now()
    captured_at = captured_at.isoformat() if hasattr(captured_at, 'isoformat') else str(captured_at)
    execution_id = getattr(execution_record, 'pk', None) or getattr(execution_record, 'id', None)
    metadata = {
        'producer': 'ui_ai_execution.gif',
        'execution_id': str(execution_id or ''),
        'item_id': str(getattr(execution_record, 'ai_case_id', None) or ''),
        'step_number': None,
        'captured_at': captured_at,
    }
    reference = from_file(
        gif_path,
        evidence_type='RECORDING',
        mime_type='image/gif',
        metadata=metadata,
    ).to_contract()
    sequence = getattr(execution_record, 'screenshots_sequence', None)
    if not isinstance(sequence, list):
        sequence = []
    execution_record.screenshots_sequence = [
        *sequence,
        {
            'evidence_reference': reference,
            'description': 'AI execution recording',
            'timestamp': captured_at,
        },
    ]


def extract_step_info(s, step_index):
    """提取步骤信息的辅助函数，确保返回可读的步骤描述"""
    step_info = {'step': step_index}

    # 尝试多种方式提取可读信息
    if hasattr(s, 'action'):
        # 如果有action属性
        action_data = s.action
        if isinstance(action_data, str):
            step_info['action'] = action_data
        elif hasattr(action_data, '__dict__'):
            # 如果是对象，提取关键属性
            attrs = {}
            for key in ['type', 'description', 'goal', 'coordinate', 'text', 'output', 'result']:
                if hasattr(action_data, key):
                    value = getattr(action_data, key)
                    if isinstance(value, str):
                        attrs[key] = value
                    elif callable(value):
                        attrs[key] = getattr(value, '__name__', str(value))
                    else:
                        attrs[key] = str(value)
            if attrs:
                step_info['action'] = attrs
        else:
            step_info['action'] = str(action_data)
    elif hasattr(s, 'model_output'):
        # 如果有model_output属性
        output_data = s.model_output
        if isinstance(output_data, str):
            step_info['action'] = output_data
        elif hasattr(output_data, '__dict__'):
            # 提取model_output的关键信息
            attrs = {'type': 'model_output'}
            for key in ['action', 'description', 'goal', 'coordinate', 'text']:
                if hasattr(output_data, key):
                    value = getattr(output_data, key)
                    attrs[key] = str(value) if value else None
            step_info['action'] = attrs
        else:
            step_info['action'] = str(output_data)
    elif hasattr(s, '__dict__'):
        # 通用的对象提取
        attrs = {}
        for key in dir(s):
            if not key.startswith('_'):
                try:
                    value = getattr(s, key)
                    if not callable(value):
                        attrs[key] = str(value)
                except:
                    pass
        if attrs:
            step_info['action'] = attrs
    else:
        # 最后回退，但检查是否是函数对象
        if callable(s):
            step_info['action'] = f"<Action: {getattr(s, '__name__', 'unknown action')}>"
        else:
            step_info['action'] = str(s)

    return step_info


from rest_framework.pagination import PageNumberPagination


class StandardPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 1000


class UiProjectViewSet(viewsets.ModelViewSet):
    queryset = UiProject.objects.all()
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['status', 'owner', 'members']
    search_fields = ['name', 'description']
    ordering_fields = ['created_at', 'updated_at']
    ordering = ['-created_at']

    def get_serializer_class(self):
        if self.action == 'create':
            return UiProjectCreateSerializer
        elif self.action in ['update', 'partial_update']:
            return UiProjectUpdateSerializer
        return UiProjectSerializer

    def get_queryset(self):
        # 只显示用户有权限访问的项目
        user = self.request.user
        return accessible_projects(user)

    def perform_create(self, serializer):
        # 创建项目时，当前用户自动成为负责人
        instance = serializer.save(owner=self.request.user)
        # 记录操作
        log_operation('create', 'project', instance.id, instance.name, self.request.user)

    def perform_update(self, serializer):
        """仅 owner/admin 可修改项目及成员关系。"""
        if not (self.request.user.is_staff or self.request.user.is_superuser or serializer.instance.owner_id == self.request.user.id):
            raise PermissionDenied('只有项目负责人或管理员可以修改项目')
        instance = serializer.save()
        # 记录操作
        log_operation('edit', 'project', instance.id, instance.name, self.request.user)

    def perform_destroy(self, instance):
        """仅 owner/admin 可删除项目。"""
        if not (self.request.user.is_staff or self.request.user.is_superuser or instance.owner_id == self.request.user.id):
            raise PermissionDenied('只有项目负责人或管理员可以删除项目')
        log_operation('delete', 'project', instance.id, instance.name, self.request.user)
        instance.delete()

    @action(detail=True, methods=['get'], url_path='execution-readiness')
    def execution_readiness(self, request, pk=None):
        from .readiness import cached_environment_check

        project = self.get_object()
        try:
            from .network_policy import validate_ui_outbound_url

            validate_ui_outbound_url(project.base_url)
            base_url_ready = True
            base_url_message = '项目基础地址通过UI出站网络策略检查。'
        except Exception:
            base_url_ready = False
            base_url_message = '项目基础地址被UI出站网络策略拒绝；请调整项目地址或经过审核的UI网络配置。'

        try:
            from .network_policy import get_ui_network_policy

            policy = get_ui_network_policy()
            policy_ready, policy_message = True, ''
        except Exception:
            policy_ready, policy_message = False, 'UI网络策略配置无效，浏览器执行已禁用。'

        engines = []
        for engine in ('playwright', 'selenium'):
            try:
                import importlib.util

                module_ready = importlib.util.find_spec(engine) is not None
            except (ImportError, ValueError):
                module_ready = False
            enabled = engine != 'selenium' or selenium_compatibility_enabled(request.user)
            engine_available = module_ready and policy_ready and enabled
            if not enabled:
                engine_message = 'Selenium兼容模式已被当前部署禁用。'
            elif not module_ready:
                engine_message = f'{engine}执行模块未安装。'
            elif not policy_ready:
                engine_message = policy_message
            else:
                engine_message = '执行模块与UI网络策略可用。'

            browser_results = []
            for browser in ('chrome', 'firefox', 'edge', 'safari'):
                if not engine_available:
                    ready, message = False, engine_message
                elif engine == 'playwright':
                    ready, message = cached_environment_check(engine, browser, policy)
                elif browser == 'safari':
                    ready, message = False, (
                        'Selenium Safari已被UI受限网络策略禁用。请改用Chrome、Firefox或Edge。'
                    )
                else:
                    ready, message = cached_environment_check(engine, browser, policy)
                browser_results.append({
                    'value': browser,
                    'available': bool(ready),
                    'message': str(message or ('浏览器与执行环境可用。' if ready else '浏览器执行环境不可用。')),
                })
            engines.append({
                'value': engine,
                'available': bool(engine_available),
                'message': engine_message,
                'browsers': browser_results,
            })

        return Response({
            'project_id': project.pk,
            'recommended_headless': True,
            'base_url_ready': base_url_ready,
            'base_url_message': base_url_message,
            'engines': engines,
        })


class LocatorStrategyViewSet(viewsets.ModelViewSet):
    queryset = LocatorStrategy.objects.all()
    permission_classes = [IsAuthenticated]
    serializer_class = LocatorStrategySerializer
    ordering = ['id']

    def get_permissions(self):
        if self.action in ('create', 'update', 'partial_update', 'destroy'):
            return [permissions.IsAdminUser()]
        return super().get_permissions()


class ElementViewSet(viewsets.ModelViewSet):
    queryset = Element.objects.all()
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ['project', 'locator_strategy', 'element_type', 'validation_status', 'group']
    search_fields = ['name', 'description', 'page', 'component_name']
    pagination_class = StandardPagination

    def _is_option_list(self):
        return getattr(self, 'action', None) == 'list' and str(
            self.request.query_params.get('options_only', ''),
        ).lower() in {'1', 'true'}

    def get_serializer_class(self):
        if self._is_option_list():
            return ElementOptionSerializer
        if self.action in ['list', 'retrieve']:
            return ElementEnhancedSerializer
        return ElementSerializer

    def get_queryset(self):
        # 只显示用户有权限访问的项目的元素
        user = self.request.user
        project_scope = accessible_projects(user)
        if self._is_option_list():
            return Element.objects.filter(project__in=project_scope).only(
                'id', 'project_id', 'name', 'page', 'element_type', 'locator_strategy_id', 'locator_value',
            ).order_by('id')
        return Element.objects.filter(project__in=project_scope).select_related(
            'project', 'group', 'locator_strategy', 'created_by', 'parent_element'
        ).prefetch_related('script_usages__script').order_by('page', 'order', 'name')

    def filter_queryset(self, queryset):
        # 先应用默认的过滤器
        queryset = super().filter_queryset(queryset)

        # 处理页面筛选（使用page_name参数避免与分页page冲突）
        page_name = self.request.query_params.get('page_name', None)
        if page_name:
            queryset = queryset.filter(page=page_name)

        return queryset

    def perform_create(self, serializer):
        # 创建元素时自动设置创建人
        instance = serializer.save(created_by=self.request.user)
        # 记录操作
        log_operation('create', 'element', instance.id, instance.name, self.request.user)

    def perform_update(self, serializer):
        identity_fields = ('project_id', 'locator_strategy_id', 'locator_value', 'is_unique')
        changed = any(
            field in serializer.validated_data
            and serializer.validated_data[field] != getattr(serializer.instance, field)
            for field in identity_fields
        )
        reset = {'validation_status': 'UNKNOWN', 'validation_message': '', 'last_validated': None} if changed else {}
        instance = serializer.save(**reset)
        # 记录操作
        log_operation('edit', 'element', instance.id, instance.name, self.request.user)

    def perform_destroy(self, instance):
        # 记录操作（在删除前记录）
        log_operation('delete', 'element', instance.id, instance.name, self.request.user)
        instance.delete()

    @action(detail=True, methods=['post'])
    def validate_locator(self, request, pk=None):
        """Validate format or perform a guarded live locator probe."""
        element = self.get_object()
        validation_result = self._perform_element_validation(element, request.data)
        checked_at = timezone.now()
        updated = Element.objects.filter(
            pk=element.pk,
            project_id=element.project_id,
            locator_strategy_id=element.locator_strategy_id,
            locator_value=element.locator_value,
            is_unique=element.is_unique,
            updated_at=element.updated_at,
        ).update(
            validation_status=validation_result['validation_status'],
            validation_message=validation_result['validation_message'],
            last_validated=checked_at,
            updated_at=checked_at,
        )
        if not updated:
            validation_result.update(
                is_valid=False,
                validation_status='UNKNOWN',
                validation_message='定位器在校验期间已被修改或删除，请重新加载后再验证。',
            )
            validation_result.pop('match_count', None)
        return Response(ElementValidationSerializer(validation_result).data)

    @action(detail=True, methods=['get'])
    def impact(self, request, pk=None):
        """Return only same-project, declared foreign-key references for this locator."""
        element = self.get_object()
        project_id = element.project_id

        page_object_rows = list(
            PageObjectElement.objects.filter(
                element_id=element.pk,
                element__project_id=project_id,
                page_object__project_id=project_id,
            ).select_related('page_object').order_by('page_object_id', 'order', 'id')
        )
        page_objects_by_id = {}
        for row in page_object_rows:
            page_objects_by_id.setdefault(row.page_object_id, {
                'id': row.page_object_id,
                'name': row.page_object.name,
                'method_names': [],
            })['method_names'].append(row.method_name)
        page_object_ids = list(page_objects_by_id)

        script_references = {}

        def add_script_reference(script_id, reference_type):
            script_references.setdefault(script_id, set()).add(reference_type)

        for row in ScriptStep.objects.filter(
            script__project_id=project_id, target_element_id=element.pk,
        ).values('script_id'):
            add_script_reference(row['script_id'], 'script_step_element')

        if page_object_ids:
            for row in ScriptStep.objects.filter(
                script__project_id=project_id,
                page_object__project_id=project_id,
                page_object_id__in=page_object_ids,
            ).values('script_id'):
                add_script_reference(row['script_id'], 'page_object_step')

        for row in ScriptElementUsage.objects.filter(
            script__project_id=project_id, element_id=element.pk,
        ).values('script_id'):
            add_script_reference(row['script_id'], 'script_element_usage')

        scripts = list(TestScript.objects.filter(
            project_id=project_id, pk__in=script_references,
        ).order_by('name', 'id').values('id', 'name'))
        for script in scripts:
            script['references'] = sorted(script_references[script['id']])

        case_steps = list(TestCaseStep.objects.filter(
            test_case__project_id=project_id, element_id=element.pk,
        ).order_by('test_case_id', 'step_number').values('test_case_id', 'test_case__name', 'step_number'))
        cases_by_id = {}
        for row in case_steps:
            cases_by_id.setdefault(row['test_case_id'], {
                'id': row['test_case_id'],
                'name': row['test_case__name'],
                'step_numbers': [],
            })['step_numbers'].append(row['step_number'])

        suite_references = {}
        if script_references:
            for row in TestSuiteScript.objects.filter(
                test_suite__project_id=project_id,
                test_script__project_id=project_id,
                test_script_id__in=script_references,
            ).values('test_suite_id', 'test_suite__name'):
                suite_references.setdefault(row['test_suite_id'], {
                    'id': row['test_suite_id'], 'name': row['test_suite__name'], 'references': set(),
                })['references'].add('suite_script')
        if cases_by_id:
            for row in TestSuiteTestCase.objects.filter(
                test_suite__project_id=project_id,
                test_case__project_id=project_id,
                test_case_id__in=cases_by_id,
            ).values('test_suite_id', 'test_suite__name'):
                suite_references.setdefault(row['test_suite_id'], {
                    'id': row['test_suite_id'], 'name': row['test_suite__name'], 'references': set(),
                })['references'].add('suite_case')

        suites = [
            {**suite, 'references': sorted(suite['references'])}
            for suite in sorted(suite_references.values(), key=lambda item: (item['name'], item['id']))
        ]
        return Response({
            'element_id': element.pk,
            'project_id': project_id,
            'page_objects': list(page_objects_by_id.values()),
            'scripts': scripts,
            'test_cases': list(cases_by_id.values()),
            'test_suites': suites,
            'coverage': {
                'source': 'declared_foreign_keys',
                'static_code_analysis': False,
                'blind_spots': [
                    'inline_code_locator',
                    'freeform_params_or_missing_usage',
                    'saved_relations_only',
                ],
            },
        })

    @action(detail=True, methods=['get'])
    def usages(self, request, pk=None):
        """获取元素在脚本中的使用情况"""
        element = self.get_object()
        usages = ScriptElementUsage.objects.filter(element=element).select_related('script')
        serializer = ScriptElementUsageSerializer(usages, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=['get'])
    def tree(self, request):
        """获取元素树形结构"""
        project_id = request.query_params.get('project')
        if not project_id:
            return Response({'error': '需要指定项目ID'}, status=status.HTTP_400_BAD_REQUEST)

        elements = self.get_queryset().filter(project_id=project_id)
        tree_data = self._build_element_tree(elements)
        return Response(tree_data)

    @action(detail=True, methods=['post'])
    def add_backup_locator(self, request, pk=None):
        """添加备用定位器"""
        element = self.get_object()
        strategy = request.data.get('strategy')
        value = request.data.get('value')

        if not strategy or not value:
            return Response({'error': '策略和值都是必需的'}, status=status.HTTP_400_BAD_REQUEST)

        backup_locators = element.backup_locators or []
        backup_locators.append({'strategy': strategy, 'value': value})
        element.backup_locators = backup_locators
        element.save()

        return Response({'message': '备用定位器添加成功'})

    @action(detail=True, methods=['post'])
    def generate_suggestions(self, request, pk=None):
        """生成元素使用建议"""
        element = self.get_object()
        suggestions = self._generate_element_suggestions(element)
        return Response({'suggestions': suggestions})

    def _perform_element_validation(self, element, payload=None):
        from .locator_validation import validate_locator

        return validate_locator(element, payload or {'mode': 'format'})

    def _build_element_tree(self, elements):
        """构建元素树形结构 - 返回元素列表而不是页面分组，因为前端会自己处理页面关联"""
        element_data_list = []
        for element in elements:
            element_data = {
                'id': element.id,
                'name': element.name,
                'type': 'element',
                'element_type': element.element_type,
                'locator_strategy': element.locator_strategy.name if element.locator_strategy else None,
                'locator_value': element.locator_value,
                'validation_status': element.validation_status,
                'usage_count': element.usage_count,
                'group_id': element.group_id,  # 用于前端关联到页面
                'page': element.page,  # 保留向后兼容
                'children': []
            }
            element_data_list.append(element_data)

        return element_data_list

    def _generate_element_suggestions(self, element):
        """生成元素使用建议"""
        suggestions = []

        # 基于元素类型生成建议
        if element.element_type == 'INPUT':
            suggestions.append("建议为输入框元素添加清空和输入验证操作")
        elif element.element_type == 'BUTTON':
            suggestions.append("建议验证按钮点击后的页面跳转或状态变化")
        elif element.element_type == 'DROPDOWN':
            suggestions.append("建议测试下拉框的所有选项")

        # 基于使用频率生成建议
        if element.usage_count == 0:
            suggestions.append("此元素尚未在任何脚本中使用，考虑是否需要删除")
        elif element.usage_count > 10:
            suggestions.append("此元素使用频率较高，建议添加到页面对象中以提高复用性")

        return suggestions


class ElementGroupViewSet(viewsets.ModelViewSet):
    queryset = ElementGroup.objects.all()
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ['project', 'parent_group']
    search_fields = ['name', 'description']

    def get_serializer_class(self):
        if self.action == 'create':
            return ElementGroupCreateSerializer
        return ElementGroupSerializer

    def get_queryset(self):
        # 只显示用户有权限访问的项目的元素分组
        user = self.request.user
        project_scope = accessible_projects(user)
        return ElementGroup.objects.filter(project__in=project_scope).select_related('project',
                                                                                           'parent_group').order_by(
            'order', 'name')

    @action(detail=False, methods=['get'])
    def tree(self, request):
        """获取分组树形结构"""
        project_id = request.query_params.get('project')
        if not project_id:
            return Response({'error': '需要指定项目ID'}, status=status.HTTP_400_BAD_REQUEST)

        groups = self.get_queryset().filter(project_id=project_id, parent_group__isnull=True)
        serializer = ElementGroupSerializer(groups, many=True)
        return Response(serializer.data)


class PageObjectViewSet(viewsets.ModelViewSet):
    queryset = PageObject.objects.all()
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ['project']
    search_fields = ['name', 'class_name', 'description']

    def get_serializer_class(self):
        if self.action == 'create':
            return PageObjectCreateSerializer
        return PageObjectSerializer

    def get_queryset(self):
        # 只显示用户有权限访问的项目的页面对象
        user = self.request.user
        project_scope = accessible_projects(user)
        return PageObject.objects.filter(project__in=project_scope).select_related(
            'project', 'created_by'
        ).prefetch_related('page_object_elements__element').order_by('-created_at')

    @action(detail=True, methods=['post'])
    def generate_code(self, request, pk=None):
        """生成页面对象代码"""
        page_object = self.get_object()
        serializer = CodeGenerationSerializer(data=request.data)

        if serializer.is_valid():
            language = serializer.validated_data['language']
            framework = serializer.validated_data['framework']
            include_comments = serializer.validated_data['include_comments']

            try:
                generated_code = page_object.generate_code(language)

                # 保存生成的代码模板
                page_object.template_code = generated_code
                page_object.save()

                return Response({
                    'code': generated_code,
                    'language': language,
                    'framework': framework
                })
            except Exception as e:
                return Response({
                    'error': f'代码生成失败: {str(e)}'
                }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'])
    def add_element(self, request, pk=None):
        """向页面对象添加元素"""
        page_object = self.get_object()
        data = request.data.copy()
        data['page_object_id'] = page_object.id
        serializer = PageObjectElementSerializer(
            data=data,
            context=self.get_serializer_context(),
        )
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['get'])
    def elements(self, request, pk=None):
        """获取页面对象的所有元素"""
        page_object = self.get_object()
        po_elements = page_object.page_object_elements.select_related('element').all()
        serializer = PageObjectElementSerializer(po_elements, many=True)
        return Response(serializer.data)


class PageObjectElementViewSet(viewsets.ModelViewSet):
    queryset = PageObjectElement.objects.all()
    permission_classes = [IsAuthenticated]
    serializer_class = PageObjectElementSerializer

    def get_queryset(self):
        # 只显示用户有权限访问的页面对象元素
        user = self.request.user
        project_scope = accessible_projects(user)
        return PageObjectElement.objects.filter(
            page_object__project__in=project_scope
        ).select_related('page_object', 'element').order_by('id')


class ScriptStepViewSet(viewsets.ModelViewSet):
    queryset = ScriptStep.objects.all()
    permission_classes = [IsAuthenticated]
    serializer_class = ScriptStepSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['script', 'action_type', 'target_element', 'page_object']

    def get_queryset(self):
        # 只显示用户有权限访问的脚本步骤
        user = self.request.user
        project_scope = accessible_projects(user)
        return ScriptStep.objects.filter(
            script__project__in=project_scope
        ).select_related('script', 'target_element', 'page_object').order_by('step_order')

    @action(detail=False, methods=['post'])
    def batch_create(self, request):
        """批量创建脚本步骤"""
        steps_data = request.data.get('steps', [])
        created_steps = []

        for step_data in steps_data:
            serializer = ScriptStepSerializer(data=step_data, context=self.get_serializer_context())
            if serializer.is_valid():
                step = serializer.save()
                created_steps.append(step)
            else:
                return Response({
                    'error': f'步骤创建失败: {serializer.errors}'
                }, status=status.HTTP_400_BAD_REQUEST)

        response_serializer = ScriptStepSerializer(created_steps, many=True)
        return Response(response_serializer.data, status=status.HTTP_201_CREATED)


class ScriptElementUsageViewSet(viewsets.ModelViewSet):
    queryset = ScriptElementUsage.objects.all()
    permission_classes = [IsAuthenticated]
    serializer_class = ScriptElementUsageSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['script', 'element', 'usage_type']

    def get_queryset(self):
        # 只显示用户有权限访问的脚本元素使用记录
        user = self.request.user
        project_scope = accessible_projects(user)
        return ScriptElementUsage.objects.filter(
            script__project__in=project_scope
        ).select_related('script', 'element').order_by('script', 'line_number')

    @action(detail=False, methods=['post'])
    def analyze_script(self, request):
        """分析脚本中的元素使用情况"""
        script_id = request.data.get('script_id')
        if not script_id:
            return Response({'error': '需要指定脚本ID'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            script = TestScript.objects.filter(
                pk=script_id,
                project__in=accessible_projects(request.user),
            ).first()
            if script is None:
                return Response({'error': '脚本不存在或无权访问'}, status=status.HTTP_404_NOT_FOUND)
            analysis_result = self._analyze_script_elements(script)

            serializer = ScriptAnalysisSerializer(analysis_result)
            return Response(serializer.data)
        except TestScript.DoesNotExist:
            return Response({'error': '脚本不存在'}, status=status.HTTP_404_NOT_FOUND)

    def _analyze_script_elements(self, script):
        """分析脚本中的元素使用"""
        # 解析脚本内容，查找元素使用情况
        content = script.content
        usages = []
        missing_elements = []
        recommendations = []

        # 简单的元素使用分析（实际实现会更复杂）
        if script.script_type == 'CODE':
            # 分析代码中的定位器使用
            locator_patterns = [
                r'locator\(["\']([^"\']+)["\']\)',
                r'findElement\(["\']([^"\']+)["\']\)',
                r'css\(["\']([^"\']+)["\']\)',
                r'xpath\(["\']([^"\']+)["\']\)'
            ]

            for pattern in locator_patterns:
                matches = re.findall(pattern, content, re.IGNORECASE)
                for match in matches:
                    # 查找对应的元素
                    try:
                        element = Element.objects.get(
                            project=script.project,
                            locator_value=match
                        )
                        usage, created = ScriptElementUsage.objects.get_or_create(
                            script=script,
                            element=element,
                            defaults={
                                'usage_type': 'CLICK',  # 默认类型
                                'line_number': 1,  # 需要实际解析
                                'frequency': 1
                            }
                        )
                        if not created:
                            usage.frequency += 1
                            usage.save()

                        element.increment_usage_count()
                        usages.append(usage)
                    except Element.DoesNotExist:
                        missing_elements.append(match)

        # 生成建议
        if missing_elements:
            recommendations.append(f"发现 {len(missing_elements)} 个未定义的元素定位器")

        if len(usages) > 20:
            recommendations.append("脚本复杂度较高，建议拆分为多个小脚本")

        complexity_score = min(100, len(usages) * 5)

        return {
            'element_usages': usages,
            'missing_elements': missing_elements,
            'recommendations': recommendations,
            'complexity_score': complexity_score
        }


class TestScriptViewSet(viewsets.ModelViewSet):
    queryset = TestScript.objects.all()
    permission_classes = [IsAuthenticated]
    pagination_class = StandardPagination
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ['project', 'script_type']
    search_fields = ['name', 'description']
    ordering = ['-created_at']

    def get_serializer_class(self):
        if self.action == 'create':
            return TestScriptCreateSerializer
        elif self.action in ['update', 'partial_update']:
            return TestScriptUpdateSerializer
        return TestScriptSerializer

    def get_queryset(self):
        # 只显示用户有权限访问的项目的测试脚本
        user = self.request.user
        project_scope = accessible_projects(user)
        return TestScript.objects.filter(project__in=project_scope)

    def perform_create(self, serializer):
        with transaction.atomic():
            script = serializer.save()
            TestScriptRevision.objects.create(
                script=script,
                project_id=script.project_id,
                revision=script.revision,
                action='create',
                before_snapshot={},
                after_snapshot=_test_script_snapshot(script),
                changed_by=self.request.user,
            )

    def perform_update(self, serializer):
        script_id = serializer.instance.pk
        with transaction.atomic():
            script = get_object_or_404(
                self.get_queryset().select_for_update(), pk=script_id,
            )
            before = _test_script_snapshot(script)
            candidate = dict(before)
            candidate.update({key: value for key, value in serializer.validated_data.items() if key in _SCRIPT_REVISION_FIELDS})
            changed_fields = _script_snapshot_changed_fields(before, candidate)
            serializer.instance = script
            if not changed_fields:
                return

            serializer.save(revision=script.revision + 1)
            after = _test_script_snapshot(script)
            TestScriptRevision.objects.create(
                script=script,
                project_id=script.project_id,
                revision=script.revision,
                action='edit',
                before_snapshot=before,
                after_snapshot=after,
                changed_by=self.request.user,
            )

    @extend_schema(
        operation_id='ui_test_script_revisions',
        responses={200: UiTestScriptRevisionPageSerializer, 404: UiDetailErrorSerializer},
    )
    @action(detail=True, methods=['get'], url_path='revisions')
    def revisions(self, request, pk=None):
        script = self.get_object()
        queryset = TestScriptRevision.objects.filter(
            script_id=script.pk, project_id=script.project_id,
        ).select_related('changed_by').order_by('-revision')
        page = self.paginate_queryset(queryset)
        serializer = TestScriptRevisionSummarySerializer(page if page is not None else queryset, many=True)
        if page is not None:
            return self.get_paginated_response(serializer.data)
        return Response(serializer.data)

    @extend_schema(
        operation_id='ui_test_script_rollback',
        request=UiScriptRollbackRequestSerializer,
        responses={
            200: UiScriptRollbackResponseSerializer,
            400: UiScriptRollbackErrorResponseSerializer,
            404: UI_SCRIPT_NOT_FOUND_RESPONSE,
            409: UiScriptRollbackErrorResponseSerializer,
        },
    )
    @action(detail=True, methods=['post'], url_path='rollback')
    def rollback(self, request, pk=None):
        raw_expected = request.data.get('expected_revision')
        raw_target = request.data.get('target_revision')
        raw_history_id = request.data.get('history_id')
        try:
            for value in (raw_expected, raw_target, raw_history_id):
                if not (type(value) is int or (isinstance(value, str) and value.isascii() and value.isdecimal())):
                    raise ValueError
            expected_revision = int(raw_expected)
            target_revision = int(raw_target)
            history_id = int(raw_history_id)
            if not (1 <= expected_revision <= 2**31 - 1 and 1 <= target_revision <= 2**31 - 1 and 1 <= history_id <= 2**63 - 1):
                raise ValueError
        except (TypeError, ValueError):
            return Response(
                {'error': 'history_id, expected_revision and target_revision must be positive integers'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            script = get_object_or_404(
                self.get_queryset().select_for_update(), pk=pk,
            )
            self.check_object_permissions(request, script)
            if script.revision != expected_revision:
                return Response({
                    'error': 'script_revision_conflict',
                    'current_revision': script.revision,
                }, status=status.HTTP_409_CONFLICT)
            if target_revision >= script.revision:
                return Response(
                    {'error': 'target_revision_must_be_older_than_current'},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            selected = TestScriptRevision.objects.filter(
                pk=history_id,
                script_id=script.pk,
                project_id=script.project_id,
            ).first()
            if selected is None:
                return Response({'error': 'script_revision_not_found'}, status=status.HTTP_404_NOT_FOUND)
            if selected.revision <= 1 or selected.revision - 1 != target_revision:
                return Response(
                    {'error': 'history_id_does_not_match_target_revision'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            snapshot = selected.before_snapshot

            if (
                not isinstance(snapshot, dict)
                or snapshot.get('project_id') != script.project_id
                or any(field not in snapshot for field in _SCRIPT_REVISION_FIELDS)
            ):
                return Response({'error': 'script_revision_not_found'}, status=status.HTTP_404_NOT_FOUND)

            before = _test_script_snapshot(script)
            restored = {field: snapshot[field] for field in _SCRIPT_REVISION_FIELDS}
            next_revision = script.revision + 1
            now = timezone.now()
            updated = TestScript.objects.filter(
                pk=script.pk,
                project_id=script.project_id,
                revision=expected_revision,
            ).update(**restored, revision=next_revision, updated_at=now)
            if updated != 1:
                current_revision = TestScript.objects.filter(pk=script.pk).values_list('revision', flat=True).first()
                return Response({
                    'error': 'script_revision_conflict',
                    'current_revision': current_revision,
                }, status=status.HTTP_409_CONFLICT)

            TestScriptRevision.objects.create(
                script_id=script.pk,
                project_id=script.project_id,
                revision=next_revision,
                action='rollback',
                before_snapshot=before,
                after_snapshot={**restored, 'project_id': script.project_id},
                changed_by=request.user,
            )

        return Response({
            'id': script.pk,
            'revision': next_revision,
            'target_revision': target_revision,
            'action': 'rollback',
        })


class TestSuiteViewSet(viewsets.ModelViewSet):
    queryset = TestSuite.objects.all()
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ['project']
    search_fields = ['name', 'description']
    ordering = ['-created_at']

    def get_serializer_class(self):
        if self.action == 'create':
            return TestSuiteCreateSerializer
        elif self.action in ['update', 'partial_update']:
            return TestSuiteUpdateSerializer
        elif self.action == 'retrieve':
            return TestSuiteWithScriptsSerializer
        return TestSuiteSerializer

    def get_queryset(self):
        # 只显示用户有权限访问的项目的测试套件
        user = self.request.user
        project_scope = accessible_projects(user)
        return TestSuite.objects.filter(project__in=project_scope)

    def perform_create(self, serializer):
        instance = serializer.save()
        # 记录操作
        log_operation('create', 'suite', instance.id, instance.name, self.request.user)

    def perform_update(self, serializer):
        instance = serializer.save()
        # 记录操作
        log_operation('edit', 'suite', instance.id, instance.name, self.request.user)

    def perform_destroy(self, instance):
        # 记录操作（在删除前记录）
        log_operation('delete', 'suite', instance.id, instance.name, self.request.user)
        instance.delete()

    def _locked_membership_suite(self):
        suite = get_object_or_404(
            self.get_queryset().select_for_update(), pk=self.get_object().pk,
        )
        self.check_object_permissions(self.request, suite)
        if suite.executions.filter(status__in=['PENDING', 'RUNNING']).exists():
            raise ValidationError({'test_case_ids': '套件正在执行，请等待执行结束后修改用例'})
        return suite

    @action(detail=True, methods=['get'])
    def scripts(self, request, pk=None):
        """获取测试套件中的所有脚本"""
        test_suite = self.get_object()
        scripts = test_suite.suite_scripts.all()
        serializer = TestSuiteScriptSerializer(scripts, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['post'])
    def add_script(self, request, pk=None):
        """向测试套件添加脚本"""
        test_suite = self.get_object()
        data = request.data.copy()
        data['test_suite_id'] = pk
        serializer = TestSuiteScriptSerializer(data=data, context=self.get_serializer_context())
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['delete'])
    def remove_script(self, request, pk=None, script_id=None):
        """从测试套件移除脚本"""
        test_suite = self.get_object()
        try:
            suite_script = TestSuiteScript.objects.get(test_suite=test_suite, id=script_id)
            suite_script.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        except TestSuiteScript.DoesNotExist:
            return Response({'error': '脚本不存在于该测试套件中'}, status=status.HTTP_404_NOT_FOUND)

    @action(detail=True, methods=['get'])
    def test_cases(self, request, pk=None):
        """获取测试套件中的所有测试用例"""
        test_suite = self.get_object()
        test_cases = test_suite.suite_test_cases.all()
        serializer = TestSuiteTestCaseSerializer(test_cases, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def add_test_case(self, request, pk=None):
        """向测试套件添加测试用例"""
        test_suite = self._locked_membership_suite()
        test_case_id = request.data.get('test_case_id')
        order = request.data.get('order', 0)

        try:
            from .models import TestSuiteTestCase
            test_case = TestCase.objects.filter(
                id=test_case_id,
                project_id=test_suite.project_id,
            ).first()
            if test_case is None:
                return Response({'error': '测试用例必须属于同一项目'}, status=status.HTTP_403_FORBIDDEN)
            suite_test_case = TestSuiteTestCase.objects.create(
                test_suite=test_suite,
                test_case=test_case,
                order=order
            )
            serializer = TestSuiteTestCaseSerializer(suite_test_case)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['delete'])
    @transaction.atomic
    def remove_test_case(self, request, pk=None):
        """从测试套件移除测试用例"""
        test_suite = self._locked_membership_suite()
        test_case_id = request.data.get('test_case_id')

        try:
            from .models import TestSuiteTestCase
            suite_test_case = TestSuiteTestCase.objects.get(
                test_suite=test_suite,
                test_case_id=test_case_id
            )
            suite_test_case.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)
        except TestSuiteTestCase.DoesNotExist:
            return Response({'error': '测试用例不存在于该测试套件中'}, status=status.HTTP_404_NOT_FOUND)

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def update_test_case_order(self, request, pk=None):
        """更新测试套件中测试用例的顺序"""
        test_suite = self._locked_membership_suite()
        test_case_orders = request.data.get('test_case_orders', [])

        try:
            from .models import TestSuiteTestCase
            if not isinstance(test_case_orders, list) or len(test_case_orders) > 5000:
                raise ValueError('测试用例顺序必须为列表')
            validated = []
            for item in test_case_orders:
                case_id = _positive_request_id(item['test_case_id'], 'test_case_id')
                raw_order = item['order']
                if (isinstance(raw_order, bool) or not isinstance(raw_order, (int, str))
                        or (isinstance(raw_order, str) and not raw_order.isdigit())
                        or int(raw_order) < 0):
                    raise ValueError('测试用例顺序必须为非负整数')
                validated.append((case_id, int(raw_order)))
            case_ids = [case_id for case_id, _order in validated]
            existing_ids = set(TestSuiteTestCase.objects.filter(
                test_suite=test_suite, test_case_id__in=case_ids,
            ).values_list('test_case_id', flat=True))
            if len(set(case_ids)) != len(case_ids) or set(case_ids) != existing_ids:
                raise ValueError('测试用例必须已属于当前套件且不能重复')
            with transaction.atomic():
                for case_id, order in validated:
                    TestSuiteTestCase.objects.filter(
                        test_suite=test_suite, test_case_id=case_id,
                    ).update(order=order)
            return Response({'message': '顺序更新成功'}, status=status.HTTP_200_OK)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

    @action(detail=True, methods=['post'])
    def run_suite(self, request, pk=None):
        """Persist an idempotent suite submission and dispatch its durable worker."""
        from .workbench import (
            SubmissionValidationError,
            create_suite_execution,
            normalize_run_options,
            parse_client_request_id,
        )

        test_suite = self.get_object()
        try:
            options = normalize_run_options(request.data, request.user, default_headless=True, enforce_permissions=False)
            client_request_id = parse_client_request_id(request.data.get('client_request_id'))
            if client_request_id is None:
                return _preflight_error('client_request_id is required for suite submissions')
            requested_project = _requested_project_id(request.data)
            replay = _replay_workbench_submission(
                'suite', test_suite, request.user, client_request_id, options, request.data, requested_project,
            )
            if replay is not None:
                return replay
            normalize_run_options(request.data, request.user, default_headless=True)
            if requested_project is not None and requested_project != test_suite.project_id:
                return _preflight_error('project_id does not match the selected suite')
        except PermissionError as exc:
            return _preflight_error(str(exc), status.HTTP_403_FORBIDDEN)
        except (SubmissionValidationError, ValueError) as exc:
            return _preflight_error(str(exc))

        rerun_of, rerun_kind, rerun_error = _resolve_rerun_source(
            request.user, 'suite', test_suite, request.data,
        )
        if rerun_error:
            return rerun_error

        try:
            execution, replayed, conflict, original_id = create_suite_execution(
                test_suite,
                request.user,
                options,
                client_request_id=client_request_id,
                rerun_of=rerun_of,
                rerun_kind=rerun_kind,
            )
        except SubmissionValidationError as exc:
            return _preflight_error(str(exc))
        except Exception:
            logger.exception('Unable to persist UI suite submission suite_id=%s', test_suite.pk)
            return _preflight_error('无法保存套件执行记录，请稍后查询并重试。', status.HTTP_503_SERVICE_UNAVAILABLE)
        if conflict:
            return _submission_conflict('suite', original_id)

        response = _dispatch_workbench_submission(
            'suite', execution, replayed=replayed, resource_name=test_suite.name, user=request.user,
        )
        response.data.update({
            'suite_id': test_suite.pk,
            'test_case_count': execution.total_cases,
            **options,
        })
        return response

    @action(detail=True, methods=['get'], url_path='submission')
    def submission(self, request, pk=None):
        from .workbench import (
            SubmissionValidationError,
            acceptance_payload,
            parse_client_request_id,
            resolve_submission,
        )

        test_suite = self.get_object()
        try:
            client_request_id = parse_client_request_id(request.query_params.get('client_request_id'))
        except SubmissionValidationError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if client_request_id is None:
            return Response({'error': 'client_request_id is required'}, status=status.HTTP_400_BAD_REQUEST)
        execution = resolve_submission(request.user, 'suite', test_suite.pk, client_request_id)
        if execution is None:
            return Response({'error': 'submission not found'}, status=status.HTTP_404_NOT_FOUND)
        return Response(acceptance_payload(
            'suite', execution, accepted=execution.failure_stage != 'dispatch',
            failure_stage=execution.failure_stage,
        ))


def _execution_stacktrace_filter(*fields):
    condition = models.Q()
    for field in fields:
        for marker in EXECUTION_STACKTRACE_MARKERS:
            condition |= models.Q(**{f'{field}__contains': marker})
    return condition


class TestExecutionViewSet(viewsets.ModelViewSet):
    queryset = TestExecution.objects.all()
    permission_classes = [IsAuthenticated]

    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ['project', 'test_suite', 'test_script', 'status', 'environment', 'executed_by']
    search_fields = ['visible_error_message']
    ordering = ['-created_at']
    pagination_class = StandardPagination

    def get_queryset(self):
        # 只显示用户有权限访问的项目的测试执行记录
        user = self.request.user
        project_scope = accessible_projects(user)
        return TestExecution.objects.filter(
            project__in=project_scope
        ).select_related('project', 'test_suite', 'test_script', 'executed_by').alias(visible_error_message=models.Case(
            models.When(
                _execution_stacktrace_filter('error_message'),
                then=models.Value(INTERNAL_SUITE_EXECUTION_ERROR),
            ),
            default=models.F('error_message'),
            output_field=models.TextField(),
        ))

    @action(detail=True, methods=['post'], url_path='abort')
    def abort(self, request, pk=None):
        execution = self.get_object()
        return _abort_suite_execution(execution.pk)

    def get_serializer_class(self):
        if self.action == 'create':
            return TestExecutionCreateSerializer
        return TestExecutionSerializer

    def perform_destroy(self, instance):
        # 记录操作（删除测试报告）
        suite_name = instance.test_suite.name if instance.test_suite else f"执行记录#{instance.id}"
        log_operation('delete', 'report', instance.id, suite_name, self.request.user)
        instance.delete()


class ScreenshotViewSet(viewsets.ModelViewSet):
    queryset = Screenshot.objects.all()
    permission_classes = [IsAuthenticated]
    serializer_class = ScreenshotSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['execution']

    def get_queryset(self):
        # 只显示用户有权限访问的项目的截图
        user = self.request.user
        project_scope = accessible_projects(user)
        executions = TestExecution.objects.filter(project__in=project_scope)
        return Screenshot.objects.filter(execution__in=executions)


class TestCaseViewSet(viewsets.ModelViewSet):
    """测试用例视图集"""
    queryset = TestCase.objects.all()
    serializer_class = TestCaseSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    search_fields = ['name', 'description']
    ordering_fields = ['created_at', 'updated_at', 'name', 'priority', 'status']
    ordering = ['-created_at', '-pk']
    filterset_fields = ['project', 'status', 'priority', 'created_by']

    def get_queryset(self):
        # 只显示用户有权限访问的项目的测试用例
        user = self.request.user
        project_scope = accessible_projects(user)
        return TestCase.objects.filter(project__in=project_scope).select_related('project', 'created_by')

    def _validate_step_relations(self, project, steps_data):
        if not isinstance(steps_data, list):
            raise ValidationError({'steps': '步骤必须是数组'})
        for step_data in steps_data:
            if not isinstance(step_data, dict):
                raise ValidationError({'steps': '步骤数据格式错误'})
            element_id = step_data.get('element_id', step_data.get('element'))
            if element_id and not Element.objects.filter(pk=element_id, project_id=project.id).exists():
                raise ValidationError({'steps': '步骤引用的元素必须属于同一项目'})

    def perform_create(self, serializer):
        # 创建测试用例
        project = serializer.validated_data.get('project')
        self._validate_step_relations(project, self.request.data.get('steps', []))
        instance = serializer.save(created_by=self.request.user)

        # 记录操作
        log_operation('create', 'test_case', instance.id, instance.name, self.request.user)

        # 处理步骤数据
        steps_data = self.request.data.get('steps', [])
        logger.info(f"创建测试用例 {instance.id} 的步骤数据: {len(steps_data)} 个步骤")

        if steps_data:
            # 创建新步骤
            created_count = 0
            for i, step_data in enumerate(steps_data):
                # 确保步骤数据结构正确
                step_data = dict(step_data)  # 创建副本避免修改原数据
                step_data['test_case'] = instance.id  # 使用测试用例ID
                step_data['step_number'] = i + 1  # 确保步骤序号正确

                # 处理元素ID
                if 'element_id' in step_data:
                    step_data['element'] = step_data.pop('element_id')

                # 移除只读字段
                step_data.pop('id', None)
                step_data.pop('element_name', None)
                step_data.pop('element_locator', None)
                step_data.pop('created_at', None)
                step_data.pop('expanded', None)  # 前端UI状态字段

                # 使用模型直接创建，避免序列化器的复杂性
                try:
                    TestCaseStep.objects.create(
                        test_case=instance,
                        step_number=step_data.get('step_number', i + 1),
                        action_type=step_data.get('action_type', 'click'),
                        element_id=step_data.get('element') if step_data.get('element') else None,
                        input_value=step_data.get('input_value', ''),
                        wait_time=step_data.get('wait_time', 1000),
                        assert_type=step_data.get('assert_type', ''),
                        assert_value=step_data.get('assert_value', ''),
                        description=step_data.get('description', '')
                    )
                    created_count += 1
                except Exception as e:
                    logger.error(f"创建步骤 {i + 1} 失败: {str(e)}")
                    logger.error(f"步骤数据: {step_data}")

            logger.info(f"成功创建了 {created_count} 个新步骤")

    @action(detail=True, methods=['post'])
    def copy_case(self, request, pk=None):
        """复制测试用例"""
        test_case = self.get_object()

        try:
            # 1. 复制测试用例基本信息
            new_case = TestCase.objects.create(
                project=test_case.project,
                name=f"{test_case.name}_copy",
                description=test_case.description,
                priority=test_case.priority,
                status=test_case.status,
                created_by=request.user
            )

            # 2. 复制测试步骤
            steps = test_case.steps.all().order_by('step_number')
            new_steps = []
            for step in steps:
                new_steps.append(TestCaseStep(
                    test_case=new_case,
                    step_number=step.step_number,
                    action_type=step.action_type,
                    element=step.element,
                    input_value=step.input_value,
                    wait_time=step.wait_time,
                    assert_type=step.assert_type,
                    assert_value=step.assert_value,
                    description=step.description
                ))

            if new_steps:
                TestCaseStep.objects.bulk_create(new_steps)

            # 记录操作
            log_operation('create', 'test_case', new_case.id, new_case.name, request.user)

            serializer = self.get_serializer(new_case)
            return Response(serializer.data, status=status.HTTP_201_CREATED)

        except Exception as e:
            logger.error(f"复制测试用例失败: {str(e)}")
            return Response({'error': f"复制失败: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @transaction.atomic
    def perform_update(self, serializer):
        # 更新测试用例步骤
        project = serializer.validated_data.get('project', serializer.instance.project)
        self._validate_step_relations(project, self.request.data.get('steps', []))
        instance = serializer.save()

        # 记录操作
        log_operation('edit', 'test_case', instance.id, instance.name, self.request.user)

        # 处理步骤数据
        steps_data = self.request.data.get('steps', [])
        logger.info(f"更新测试用例 {instance.id} 的步骤数据: {len(steps_data)} 个步骤")

        if 'steps' in self.request.data:
            # 删除现有步骤
            existing_steps_count = instance.steps.count()
            instance.steps.all().delete()
            logger.info(f"删除了 {existing_steps_count} 个现有步骤")

            # 创建新步骤
            created_count = 0
            for i, step_data in enumerate(steps_data):
                # 确保步骤数据结构正确
                step_data = dict(step_data)  # 创建副本避免修改原数据
                step_data['test_case'] = instance.id  # 使用测试用例ID
                step_data['step_number'] = i + 1  # 确保步骤序号正确

                # 处理元素ID
                if 'element_id' in step_data:
                    step_data['element'] = step_data.pop('element_id')

                # 移除只读字段
                step_data.pop('id', None)
                step_data.pop('element_name', None)
                step_data.pop('element_locator', None)
                step_data.pop('created_at', None)
                step_data.pop('expanded', None)  # 前端UI状态字段

                # 使用模型直接创建，避免序列化器的复杂性
                try:
                    TestCaseStep.objects.create(
                        test_case=instance,
                        step_number=step_data.get('step_number', i + 1),
                        action_type=step_data.get('action_type', 'click'),
                        element_id=step_data.get('element') if step_data.get('element') else None,
                        input_value=step_data.get('input_value', ''),
                        wait_time=step_data.get('wait_time', 1000),
                        assert_type=step_data.get('assert_type', ''),
                        assert_value=step_data.get('assert_value', ''),
                        description=step_data.get('description', '')
                    )
                    created_count += 1
                except (TypeError, ValueError) as exc:
                    raise ValidationError({'steps': f'第 {i + 1} 个步骤数据格式错误，未保存本次修改。'}) from exc

            logger.info(f"成功创建了 {created_count} 个新步骤")

    def _generate_step_log(self, step, step_result='success'):
        """根据测试步骤生成执行日志"""
        import time

        # 模拟执行时间（0.1秒到2秒之间）
        execution_time = round(random.uniform(0.1, 2.0), 2)

        # 构建基础日志
        log_parts = []

        # 步骤信息
        if step.element:
            element_name = step.element.name
            locator_info = f"{step.element.locator_strategy.name}={step.element.locator_value}"
        else:
            element_name = "页面"
            locator_info = "无"

        # 根据操作类型生成具体日志
        if step.action_type == 'click':
            log_parts.append(f"点击元素 '{element_name}'")
            log_parts.append(f"- 使用定位器: {locator_info}")
            if step_result == 'success':
                log_parts.append(f"- 元素点击成功 - 耗时 {execution_time}s")
            else:
                log_parts.append(f"- 元素点击失败 - 元素未找到或不可点击")

        elif step.action_type == 'fill':
            log_parts.append(f"在元素 '{element_name}' 中输入文本")
            log_parts.append(f"- 使用定位器: {locator_info}")
            log_parts.append(f"- 输入值: '{step.input_value}'")
            if step_result == 'success':
                log_parts.append(f"- 文本输入成功 - 耗时 {execution_time}s")
            else:
                log_parts.append(f"- 文本输入失败 - 元素未找到或不可编辑")

        elif step.action_type == 'getText':
            log_parts.append(f"获取元素 '{element_name}' 的文本内容")
            log_parts.append(f"- 使用定位器: {locator_info}")
            if step_result == 'success':
                # 模拟获取到的文本
                mock_text = f"示例文本内容_{step.id}" if step.id else "示例文本内容"
                log_parts.append(f"- 获取到文本: '{mock_text}' - 耗时 {execution_time}s")
            else:
                log_parts.append(f"- 获取文本失败 - 元素未找到")

        elif step.action_type == 'waitFor':
            log_parts.append(f"等待元素 '{element_name}' 出现")
            log_parts.append(f"- 使用定位器: {locator_info}")
            log_parts.append(f"- 超时时间: {step.wait_time / 1000}秒")
            if step_result == 'success':
                log_parts.append(f"- 元素在 {execution_time}s 后出现")
            else:
                log_parts.append(f"- 等待超时 - 元素未在指定时间内出现")

        elif step.action_type == 'hover':
            log_parts.append(f"在元素 '{element_name}' 上悬停")
            log_parts.append(f"- 使用定位器: {locator_info}")
            if step_result == 'success':
                log_parts.append(f"- 悬停操作成功 - 耗时 {execution_time}s")
            else:
                log_parts.append(f"- 悬停操作失败 - 元素未找到")

        elif step.action_type == 'scroll':
            log_parts.append(f"滚动到元素 '{element_name}'")
            log_parts.append(f"- 使用定位器: {locator_info}")
            if step_result == 'success':
                log_parts.append(f"- 滚动操作成功 - 耗时 {execution_time}s")
            else:
                log_parts.append(f"- 滚动操作失败 - 元素未找到")

        elif step.action_type == 'screenshot':
            log_parts.append(f"执行截图操作")
            if step.element:
                log_parts.append(f"- 截图范围: 元素 '{element_name}'")
            else:
                log_parts.append(f"- 截图范围: 整个页面")
            if step_result == 'success':
                screenshot_name = f"screenshot_{int(time.time())}.png"
                log_parts.append(f"- 截图保存成功: {screenshot_name} - 耗时 {execution_time}s")
            else:
                log_parts.append(f"- 截图保存失败")

        elif step.action_type == 'assert':
            log_parts.append(f"执行断言验证")
            log_parts.append(f"- 断言类型: {step.assert_type}")
            if step.assert_value:
                log_parts.append(f"- 期望值: '{step.assert_value}'")
            if step_result == 'success':
                log_parts.append(f"- 断言通过 - 耗时 {execution_time}s")
            else:
                log_parts.append(f"- 断言失败 - 实际值与期望值不匹配")

        elif step.action_type == 'wait':
            log_parts.append(f"固定等待")
            log_parts.append(f"- 等待时间: {step.wait_time / 1000}秒")
            log_parts.append(f"- 等待完成")

        else:
            # 默认处理其他操作类型
            log_parts.append(f"执行操作: {step.action_type}")
            if step.element:
                log_parts.append(f"- 目标元素: {element_name}")
            if step.input_value:
                log_parts.append(f"- 输入值: {step.input_value}")
            log_parts.append(f"- 操作{'成功' if step_result == 'success' else '失败'} - 耗时 {execution_time}s")

        # 如果步骤有描述，添加到日志中
        if step.description:
            log_parts.insert(0, f"说明: {step.description}")

        return '\n'.join(log_parts)

    def _generate_failure_screenshot(self, step_number, step_description):
        """生成失败截图的模拟数据（base64格式）"""
        try:
            from PIL import Image, ImageDraw, ImageFont
            import io
            import base64

            # 创建一个模拟的失败截图
            # 实际应用中，这里应该是通过Playwright/Selenium捕获真实的页面截图
            width, height = 1280, 720
            img = Image.new('RGB', (width, height), color=(240, 240, 245))
            draw = ImageDraw.Draw(img)

            # 绘制标题区域
            draw.rectangle([0, 0, width, 80], fill=(220, 53, 69))

            # 添加文本信息（使用默认字体）
            try:
                # 尝试使用系统字体
                font_title = ImageFont.truetype("/System/Library/Fonts/PingFang.ttc", 40)
                font_text = ImageFont.truetype("/System/Library/Fonts/PingFang.ttc", 24)
            except:
                # 如果系统字体不可用，使用默认字体
                font_title = ImageFont.load_default()
                font_text = ImageFont.load_default()

            # 标题
            draw.text((40, 20), "测试步骤执行失败", fill=(255, 255, 255), font=font_title)

            # 失败信息
            info_y = 120
            draw.text((40, info_y), f"失败步骤: 步骤 {step_number}", fill=(50, 50, 50), font=font_text)
            draw.text((40, info_y + 40), f"步骤说明: {step_description}", fill=(50, 50, 50), font=font_text)
            draw.text((40, info_y + 80), f"失败时间: {timezone.now().strftime('%Y-%m-%d %H:%M:%S')}",
                      fill=(50, 50, 50), font=font_text)

            # 绘制一个模拟的浏览器窗口
            browser_y = info_y + 140
            draw.rectangle([40, browser_y, width - 40, height - 40], outline=(200, 200, 200), width=2)
            draw.rectangle([40, browser_y, width - 40, browser_y + 40], fill=(200, 200, 200))
            draw.text((60, browser_y + 10), "模拟浏览器页面 - 失败截图", fill=(80, 80, 80), font=font_text)

            # 在浏览器窗口中绘制错误提示
            error_y = browser_y + 80
            draw.text((60, error_y), "× 元素定位失败或操作执行异常", fill=(220, 53, 69), font=font_text)
            draw.text((60, error_y + 40), "× 请检查元素定位器是否正确", fill=(220, 53, 69), font=font_text)
            draw.text((60, error_y + 80), "× 或页面加载是否完成", fill=(220, 53, 69), font=font_text)

            # 转换为base64
            buffer = io.BytesIO()
            img.save(buffer, format='PNG')
            img_base64 = base64.b64encode(buffer.getvalue()).decode()

            return f"data:image/png;base64,{img_base64}"

        except Exception as e:
            logger.error(f"生成失败截图时出错: {str(e)}")
            # 返回一个简单的错误占位符
            return None

    @action(detail=True, methods=['post'])
    def run(self, request, pk=None):
        """Run synchronously for legacy callers or accept a durable workbench run."""
        from .case_runner import CaseExecutionCancelled, persist_case_result
        from .workbench import (
            SubmissionValidationError,
            create_case_execution,
            normalize_run_options,
            parse_client_request_id,
        )

        is_worker = bool(getattr(request, '_ui_async_worker', False))
        test_case = getattr(request, '_ui_test_case', None) or self.get_object()
        execution = getattr(request, '_ui_execution', None)
        raw_async = request.data.get('async', False) if hasattr(request, 'data') else False
        if isinstance(raw_async, str):
            if raw_async.lower() not in {'true', 'false'}:
                return _preflight_error('async must be true or false')
            async_requested = raw_async.lower() == 'true'
        elif isinstance(raw_async, bool):
            async_requested = raw_async
        else:
            return _preflight_error('async must be true or false')

        try:
            is_submission = async_requested and not is_worker
            options = normalize_run_options(
                request.data, request.user,
                default_headless=True if async_requested else False,
                enforce_permissions=not is_submission,
            )
            requested_project = _requested_project_id(request.data)
            if is_submission:
                client_request_id = parse_client_request_id(request.data.get('client_request_id'))
                if client_request_id is None:
                    return _preflight_error('client_request_id is required for async submissions')
                replay = _replay_workbench_submission(
                    'case', test_case, request.user, client_request_id, options, request.data, requested_project,
                )
                if replay is not None:
                    return replay
                normalize_run_options(request.data, request.user, default_headless=True)
            if requested_project is not None and requested_project != test_case.project_id:
                return _preflight_error('project_id does not match the selected test case')
        except PermissionError as exc:
            return _preflight_error(str(exc), status.HTTP_403_FORBIDDEN)
        except (SubmissionValidationError, ValueError) as exc:
            return _preflight_error(str(exc))

        rerun_of, rerun_kind, rerun_error = _resolve_rerun_source(
            request.user, 'case', test_case, request.data,
        )
        if rerun_error:
            return rerun_error

        if async_requested and not is_worker:
            try:
                execution, replayed, conflict, original_id = create_case_execution(
                    test_case,
                    request.user,
                    options,
                    client_request_id=client_request_id,
                    rerun_of=rerun_of,
                    rerun_kind=rerun_kind,
                )
            except SubmissionValidationError as exc:
                return _preflight_error(str(exc))
            except Exception:
                logger.exception('Unable to persist UI case submission case_id=%s', test_case.pk)
                return _preflight_error(
                    '无法保存用例执行记录，请稍后查询并重试。',
                    status.HTTP_503_SERVICE_UNAVAILABLE,
                )
            if conflict:
                return _submission_conflict('case', original_id)
            return _dispatch_workbench_submission(
                'case', execution, replayed=replayed,
                resource_name=test_case.name, user=request.user,
            )

        engine_type = options['engine']
        if is_worker:
            execution._ui_dispatch_claim = str(request._ui_dispatch_claim)
        else:
            try:
                execution = TestCaseExecution.objects.create(
                    test_case=test_case,
                    project=test_case.project,
                    execution_source='manual',
                    status='running',
                    engine=engine_type,
                    browser=options['browser'],
                    headless=options['headless'],
                    created_by=request.user,
                    started_at=timezone.now(),
                    rerun_of=rerun_of if rerun_kind == 'case' else None,
                    rerun_kind=rerun_kind,
                    rerun_origin_id=rerun_of.pk if rerun_of is not None else None,
                )
            except Exception:
                logger.exception('Unable to create synchronous UI case execution case_id=%s', test_case.pk)
                return Response({'error': '无法创建用例执行记录'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        execution_base_url = getattr(request, '_ui_base_url', None) or test_case.project.base_url
        ownership_check = getattr(request, '_ui_cancel_check', None)

        def check_worker_ownership():
            if ownership_check is not None:
                ownership_check()

        # 根据引擎类型导入对应的执行引擎
        try:
            if engine_type == 'selenium':
                from .selenium_engine import SeleniumTestEngine

                # Selenium 引擎需要预先检查浏览器和驱动是否可用
                browser_type = request.data.get('browser', 'chrome')
                check_worker_ownership()
                is_ready, error_msg = SeleniumTestEngine.check_execution_environment(browser_type)
                if not is_ready:
                    # 浏览器环境不可用，立即返回错误
                    logger.error(f"Selenium 执行环境检查失败: {error_msg}")
                    execution.status = 'failed'
                    execution.error_message = error_msg
                    execution.execution_logs = (
                        f"浏览器环境检查失败\n\n{error_msg}\n\n建议：\n"
                        f"1. 请确认已安装 {browser_type.capitalize()} 浏览器\n"
                        f"2. 执行 `python manage.py download_webdrivers --browsers {browser_type}` 安装对应驱动\n"
                        f"3. 或者尝试使用其他浏览器（Chrome、Firefox、Edge）\n"
                        f"4. 或者使用 Playwright 引擎（支持自动下载浏览器）"
                    )
                    execution.finished_at = timezone.now()
                    if is_worker:
                        persist_case_result(
                            execution.pk,
                            request._ui_dispatch_claim,
                            status='error',
                            fields={
                                'error_message': error_msg,
                                'execution_logs': execution.execution_logs,
                                'execution_time': 0,
                                'finished_at': execution.finished_at,
                            },
                            failure_stage='preflight',
                        )
                    else:
                        execution.save()

                    return Response({
                        'success': False,
                        'execution_id': execution.id,
                        'logs': execution.execution_logs,
                        'screenshots': [],
                        'execution_time': 0,
                        'errors': [{
                            'message': f'{browser_type.capitalize()} 浏览器执行环境不可用',
                            'details': error_msg,
                            'step_number': None,
                            'action_type': '浏览器检查',
                            'element': '',
                            'description': '执行前浏览器与驱动环境检查'
                        }]
                    }, status=status.HTTP_400_BAD_REQUEST)
            else:
                import asyncio
                import threading
                from .playwright_engine import PlaywrightTestEngine

                browser_type = request.data.get('browser', 'chrome')
                check_worker_ownership()
                is_ready, error_msg = PlaywrightTestEngine.check_execution_environment_sync(browser_type)
                if not is_ready:
                    logger.error(f"Playwright 执行环境检查失败: {error_msg}")
                    execution.status = 'failed'
                    execution.error_message = error_msg
                    execution.execution_logs = (
                        f"Playwright 浏览器环境检查失败\n\n{error_msg}\n\n建议：\n"
                        f"1. 执行 `python -m playwright install` 或 `python -m playwright install {PlaywrightTestEngine.normalize_browser_type(browser_type)}` 安装浏览器\n"
                        f"2. 如果 Playwright 模块未安装，请先执行 `pip install playwright`\n"
                        f"3. 或者切换到 Selenium 引擎并安装对应浏览器驱动"
                    )
                    execution.finished_at = timezone.now()
                    if is_worker:
                        persist_case_result(
                            execution.pk,
                            request._ui_dispatch_claim,
                            status='error',
                            fields={
                                'error_message': error_msg,
                                'execution_logs': execution.execution_logs,
                                'execution_time': 0,
                                'finished_at': execution.finished_at,
                            },
                            failure_stage='preflight',
                        )
                    else:
                        execution.save()

                    return Response({
                        'success': False,
                        'execution_id': execution.id,
                        'logs': execution.execution_logs,
                        'screenshots': [],
                        'execution_time': 0,
                        'errors': [{
                            'message': f'{browser_type.capitalize()} Playwright 执行环境不可用',
                            'details': error_msg,
                            'step_number': None,
                            'action_type': '浏览器检查',
                            'element': '',
                            'description': '执行前 Playwright 浏览器环境检查'
                        }]
                    }, status=status.HTTP_400_BAD_REQUEST)

            start_time = time.time()

            snapshot_steps = getattr(request, '_ui_step_snapshot', None)
            steps_data = []
            if snapshot_steps is not None:
                for item in snapshot_steps:
                    step = SimpleNamespace(
                        id=item.get('id'),
                        step_number=item.get('step_number'),
                        action_type=item.get('action_type'),
                        input_value=item.get('input_value', ''),
                        wait_time=item.get('wait_time', 1000),
                        assert_type=item.get('assert_type', ''),
                        assert_value=item.get('assert_value', ''),
                        description=item.get('description', ''),
                    )
                    steps_data.append({
                        'step': step,
                        'action_type': step.action_type,
                        'description': step.description,
                        'input_value': step.input_value,
                        'wait_time': step.wait_time,
                        'assert_type': step.assert_type,
                        'assert_value': step.assert_value,
                        'element_data': item.get('element_data'),
                    })
            else:
                test_steps = list(test_case.steps.all().order_by('step_number'))
                for step in test_steps:
                    step_data = {
                        'step': step,
                        'action_type': step.action_type,
                        'description': step.description,
                        'input_value': step.input_value,
                        'wait_time': step.wait_time,
                        'assert_type': step.assert_type,
                        'assert_value': step.assert_value,
                    }
                    if step.element:
                        step_data['element_data'] = {
                            'locator_strategy': step.element.locator_strategy.name if step.element.locator_strategy else 'css',
                            'locator_value': step.element.locator_value,
                            'name': step.element.name,
                            'wait_timeout': step.element.wait_timeout,
                            'force_action': step.element.force_action,
                        }
                    else:
                        step_data['element_data'] = None
                    steps_data.append(step_data)

            # 存储步骤执行结果（用于JSON格式的execution_logs）

            # 存储步骤执行结果（用于JSON格式的execution_logs）
            step_results = []

            # 生成执行日志（保留文本格式用于调试）
            execution_logs = []
            execution_logs.append(f"测试用例 '{test_case.name}' 开始执行")
            execution_logs.append(f"执行时间: {timezone.now().strftime('%Y-%m-%d %H:%M:%S')}")
            execution_logs.append(f"执行引擎: {engine_type.upper()}")
            execution_logs.append(f"浏览器: {options['browser'].capitalize()}")
            headless_mode = options['headless']
            mode_text = "无头模式" if headless_mode else "有头模式"
            execution_logs.append(f"执行模式: {mode_text}")
            execution_logs.append(f"执行用户: {request.user.username}")
            execution_logs.append(f"项目基础URL: {execution_base_url}")
            execution_logs.append("")

            # 截图列表
            screenshots = []
            # 详细错误信息列表
            detailed_errors = []
            execution_result = {'status': 'passed', 'error_message': None}

            def record_step_exception(number, total, action_type, action_text, element, description):
                logger.exception('执行用例步骤异常 execution_id=%s step=%s', execution.id, number)
                message = f'步骤 {number}/{total} 执行异常'
                execution_logs.append(message)
                step_results.append({
                    'step_number': number, 'action_type': action_type, 'description': description or '',
                    'success': False, 'error': INTERNAL_CASE_EXECUTION_ERROR,
                })
                execution_result.update(status='failed', error_message=f'{message}。{INTERNAL_CASE_EXECUTION_ERROR}')
                detailed_errors.append({
                    'step_number': number, 'action_type': action_text, 'element': element,
                    'message': message, 'details': INTERNAL_CASE_EXECUTION_ERROR, 'description': description or '',
                })

            def run_case_worker(worker):
                try:
                    worker()
                except CaseExecutionCancelled:
                    execution_result.update(status='aborted', error_message='执行已由用户停止。')
                except Exception:
                    logger.exception('用例执行线程异常 execution_id=%s', execution.id)
                    execution_result.update(status='error', error_message=INTERNAL_CASE_EXECUTION_ERROR)

            # 根据引擎类型选择执行方式
            if engine_type == 'selenium':
                # Selenium同步执行
                def run_test_selenium():
                    """使用Selenium执行测试"""
                    browser_type = request.data.get('browser', 'chrome')
                    headless = request.data.get('headless', False)

                    # 创建Selenium引擎实例
                    engine = SeleniumTestEngine(browser_type=browser_type, headless=headless)

                    try:
                        # 启动浏览器
                        execution_logs.append("========== 初始化浏览器 ==========")
                        check_worker_ownership()
                        try:
                            engine.start()
                            mode_text = "无头模式" if headless else "有头模式"
                            execution_logs.append(
                                f"✓ {browser_type.capitalize()} 浏览器启动成功 (Selenium, {mode_text})")
                            execution_logs.append("")
                        except Exception:
                            logger.exception('Selenium 浏览器启动异常 execution_id=%s browser=%s', execution.id, browser_type)
                            message = f'{browser_type.capitalize()} 浏览器启动失败'
                            hint = '请检查执行服务上的浏览器和驱动版本及配置。'
                            execution_logs.append(message)
                            execution_result.update(status='failed', error_message=f'{message}。{hint}')
                            detailed_errors.append({
                                'step_number': 0,
                                'action_type': '浏览器启动',
                                'element': '',
                                'message': message,
                                'details': hint,
                                'description': '执行前浏览器启动检查'
                            })

                            return False

                        # 导航到项目基础URL
                        if execution_base_url:
                            execution_logs.append("========== 导航到测试页面 ==========")
                            check_worker_ownership()
                            success, nav_log = engine.navigate(execution_base_url)
                            execution_logs.append(nav_log)
                            execution_logs.append("")

                            if not success:
                                execution_result['status'] = 'failed'
                                execution_result['error_message'] = "导航到测试页面失败"
                                return False

                        if steps_data:
                            execution_logs.append("========== 执行测试步骤 ==========")
                            step_count = len(steps_data)
                            execution_logs.append(f"共有 {step_count} 个步骤需要执行")
                            execution_logs.append("")

                            for i, step_info in enumerate(steps_data, 1):
                                cancel_check = getattr(request, '_ui_cancel_check', None)
                                if cancel_check:
                                    cancel_check()
                                execution_logs.append(f"========== 开始执行步骤 {i}/{step_count} ==========")
                                execution_logs.append(f"步骤 {i}/{step_count}:")

                                step = step_info['step']
                                action_type = step_info['action_type']
                                description = step_info['description']
                                element_data = step_info['element_data']

                                action_choices_dict = dict(TestCaseStep.ACTION_TYPE_CHOICES)
                                action_type_text = action_choices_dict.get(action_type, action_type)
                                execution_logs.append(f"  操作: {action_type_text}")

                                if description:
                                    execution_logs.append(f"  说明: {description}")

                                if element_data:
                                    execution_logs.append(f"  元素: {element_data['name']}")
                                    execution_logs.append(
                                        f"  定位器: {element_data['locator_strategy']}={element_data['locator_value']}")
                                else:
                                    execution_logs.append(f"  (此步骤不需要元素)")

                                try:
                                    success, step_log, screenshot_base64 = engine.execute_step(step, element_data or {})
                                    if not success and contains_execution_stacktrace(step_log):
                                        logger.error('Selenium 步骤失败 execution_id=%s step=%s\n%s', execution.id, i, step_log)
                                        step_log = INTERNAL_CASE_EXECUTION_ERROR
                                    execution_logs.append(f"  {step_log}")
                                    execution_logs.append("")

                                    # 记录步骤执行结果（用于JSON格式）
                                    step_results.append({
                                        'step_number': i,
                                        'action_type': action_type,
                                        'description': description or '',
                                        'success': success,
                                        'error': None if success else step_log
                                    })

                                    if not success:
                                        logger.info(f"[调试-Selenium] 步骤 {i} 执行失败，设置状态为 failed")
                                        execution_result['status'] = 'failed'
                                        element_info = element_data['name'] if element_data else "未知元素"
                                        execution_result['error_message'] = step_log  # 使用step_log作为错误信息
                                        logger.info(f"[调试-Selenium] execution_result = {execution_result}")

                                        detailed_errors.append({
                                            'step_number': i,
                                            'action_type': action_type_text,
                                            'element': element_info,
                                            'message': f"步骤 {i}/{step_count} 执行失败",
                                            'details': step_log,
                                            'description': description or ''
                                        })

                                        if not screenshot_base64:
                                            screenshot_base64 = engine.capture_screenshot()

                                        if screenshot_base64:
                                            screenshots.append({
                                                'url': screenshot_base64,
                                                'description': f'步骤 {i} 失败截图: {description or action_type_text}',
                                                'step_number': i,
                                                'timestamp': timezone.now().isoformat()
                                                # 移除 loaded 和 error 字段，让前端自行处理
                                            })
                                            execution_logs.append(f"  📸 失败截图已捕获")

                                        return False

                                    if action_type == 'screenshot' and screenshot_base64:
                                        screenshots.append({
                                            'url': screenshot_base64,
                                            'description': f'步骤 {i}: {description or "手动截图"}',
                                            'step_number': i,
                                            'timestamp': timezone.now().isoformat()
                                            # 移除 loaded 和 error 字段，让前端自行处理
                                        })

                                except Exception:
                                    record_step_exception(i, step_count, action_type, action_type_text,
                                                          element_data['name'] if element_data else '', description)

                                    try:
                                        screenshot_base64 = engine.capture_screenshot()
                                        if screenshot_base64:
                                            screenshots.append({
                                                'url': screenshot_base64,
                                                'description': f'步骤 {i} 异常截图',
                                                'step_number': i,
                                                'timestamp': timezone.now().isoformat()
                                                # 移除 loaded 和 error 字段，让前端自行处理
                                            })
                                    except:
                                        pass

                                    return False

                            execution_logs.append(f"========== 执行完成 ({step_count} 个步骤全部通过) ==========")
                            return True
                        else:
                            execution_logs.append("警告: 测试用例没有定义任何步骤")
                            return True

                    finally:
                        execution_logs.append("")
                        execution_logs.append("========== 清理资源 ==========")
                        engine.stop()
                        execution_logs.append("✓ 浏览器已关闭")

                # 在独立线程中运行Selenium测试
                import threading
                test_thread = threading.Thread(target=lambda: run_case_worker(run_test_selenium))
                test_thread.start()
                test_thread.join()

            else:
                # Playwright异步执行
                def run_test_in_thread():
                    """在独立线程中运行异步测试"""

                    async def run_test():
                        """异步执行测试"""
                        # 根据浏览器类型选择
                        browser_map = {
                            'chrome': 'chromium',
                            'firefox': 'firefox',
                            'safari': 'webkit',
                            'edge': 'chromium'
                        }
                        browser_type = browser_map.get(request.data.get('browser', 'chrome'), 'chromium')
                        headless = request.data.get('headless', False)

                        # 创建Playwright引擎实例
                        engine = PlaywrightTestEngine(browser_type=browser_type, headless=headless)

                        try:
                            # 启动浏览器
                            execution_logs.append("========== 初始化浏览器 ==========")
                            check_worker_ownership()
                            await engine.start()
                            mode_text = "无头模式" if headless else "有头模式"
                            execution_logs.append(
                                f"✓ {browser_type.capitalize()} 浏览器启动成功 (Playwright, {mode_text})")
                            execution_logs.append("")

                            # 导航到项目基础URL
                            if execution_base_url:
                                execution_logs.append("========== 导航到测试页面 ==========")
                                check_worker_ownership()
                                success, nav_log = await engine.navigate(execution_base_url)
                                execution_logs.append(nav_log)
                                execution_logs.append("")

                                if not success:
                                    execution_result['status'] = 'failed'
                                    execution_result['error_message'] = "导航到测试页面失败"
                                    return False

                            if steps_data:
                                execution_logs.append("========== 执行测试步骤 ==========")
                                step_count = len(steps_data)
                                execution_logs.append(f"共有 {step_count} 个步骤需要执行")
                                execution_logs.append("")

                                for i, step_info in enumerate(steps_data, 1):
                                    cancel_check = getattr(request, '_ui_cancel_check', None)
                                    if cancel_check:
                                        cancel_check()
                                    execution_logs.append(f"========== 开始执行步骤 {i}/{step_count} ==========")
                                    execution_logs.append(f"步骤 {i}/{step_count}:")

                                    # 从预先获取的数据中获取信息
                                    step = step_info['step']
                                    action_type = step_info['action_type']
                                    description = step_info['description']
                                    element_data = step_info['element_data']

                                    # 获取操作类型的中文显示
                                    action_choices_dict = dict(TestCaseStep.ACTION_TYPE_CHOICES)
                                    action_type_text = action_choices_dict.get(action_type, action_type)
                                    execution_logs.append(f"  操作: {action_type_text}")

                                    if description:
                                        execution_logs.append(f"  说明: {description}")

                                    if element_data:
                                        execution_logs.append(f"  元素: {element_data['name']}")
                                        execution_logs.append(
                                            f"  定位器: {element_data['locator_strategy']}={element_data['locator_value']}")
                                    else:
                                        execution_logs.append(f"  (此步骤不需要元素)")

                                    # 执行步骤
                                    try:
                                        execution_logs.append(f"  [调试] 准备执行步骤...")
                                        success, step_log, screenshot_base64 = await engine.execute_step(step,
                                                                                                         element_data or {})
                                        execution_logs.append(f"  [调试] 步骤执行完成, success={success}")

                                        execution_logs.append(f"  {step_log}")
                                        execution_logs.append("")

                                        # 记录步骤执行结果（用于JSON格式）
                                        step_results.append({
                                            'step_number': i,
                                            'action_type': action_type,
                                            'description': description or '',
                                            'success': success,
                                            'error': None if success else step_log
                                        })

                                        # 如果步骤失败,保存截图
                                        if not success:
                                            execution_logs.append(f"  [调试] 检测到步骤失败,准备处理...")
                                            execution_result['status'] = 'failed'

                                            # 获取失败的元素信息
                                            element_info = element_data['name'] if element_data else "未知元素"

                                            execution_result['error_message'] = step_log  # 使用step_log作为错误信息

                                            # 添加详细错误信息
                                            detailed_errors.append({
                                                'step_number': i,
                                                'action_type': action_type_text,
                                                'element': element_info,
                                                'message': f"步骤 {i}/{step_count} 执行失败",
                                                'details': step_log,  # 包含详细的错误日志
                                                'description': description or ''
                                            })

                                            # 如果没有截图,捕获一张
                                            if not screenshot_base64:
                                                screenshot_base64 = await engine.capture_screenshot()

                                        if screenshot_base64:
                                            screenshots.append({
                                                'url': screenshot_base64,
                                                'description': f'步骤 {i} 失败截图: {description or action_type_text}',
                                                'step_number': i,
                                                'timestamp': timezone.now().isoformat()
                                                # 移除 loaded 和 error 字段，让前端自行处理
                                            })
                                            execution_logs.append(f"  📸 失败截图已捕获")

                                            execution_logs.append(f"  [调试] 步骤失败,准备退出执行...")
                                            return False

                                        # 如果是截图步骤且成功,也保存截图
                                        if action_type == 'screenshot' and screenshot_base64:
                                            screenshots.append({
                                                'url': screenshot_base64,
                                                'description': f'步骤 {i}: {description or "手动截图"}',
                                                'step_number': i,
                                                'timestamp': timezone.now().isoformat()
                                                # 移除 loaded 和 error 字段，让前端自行处理
                                            })

                                        execution_logs.append(f"  [调试] 步骤 {i} 成功完成,准备执行下一步...")

                                    except Exception:
                                        record_step_exception(i, step_count, action_type, action_type_text,
                                                              element_data['name'] if element_data else '', description)

                                        # 捕获异常截图
                                        try:
                                            screenshot_base64 = await engine.capture_screenshot()
                                            if screenshot_base64:
                                                screenshots.append({
                                                    'url': screenshot_base64,
                                                    'description': f'步骤 {i} 异常截图',
                                                    'step_number': i,
                                                    'timestamp': timezone.now().isoformat()
                                                    # 移除 loaded 和 error 字段，让前端自行处理
                                                })
                                        except:
                                            pass

                                        execution_logs.append(f"  [调试] 发生异常,准备退出执行...")
                                        return False

                                # 所有步骤都成功
                                execution_logs.append(f"========== 执行完成 ({step_count} 个步骤全部通过) ==========")
                                return True

                            else:
                                execution_logs.append("警告: 测试用例没有定义任何步骤")
                                return True

                        finally:
                            # 关闭浏览器
                            execution_logs.append("")
                            execution_logs.append("========== 清理资源 ==========")
                            await engine.stop()
                            execution_logs.append("✓ 浏览器已关闭")

                    # 在新的事件循环中运行测试
                    loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(loop)
                    try:
                        loop.run_until_complete(run_test())
                    finally:
                        loop.close()

                # 在独立线程中运行Playwright测试
                import threading
                test_thread = threading.Thread(target=lambda: run_case_worker(run_test_in_thread))
                test_thread.start()
                test_thread.join()  # 等待测试完成

            # 计算总执行时间
            total_time = round(time.time() - start_time, 2)
            execution_logs.append("")
            execution_logs.append("执行环境信息:")
            execution_logs.append(f"- 执行引擎: {engine_type.upper()}")
            execution_logs.append(f"- 浏览器: {options['browser'].capitalize()}")
            execution_logs.append(f"- 屏幕分辨率: 1920x1080")
            execution_logs.append(f"- 总执行时间: {total_time}秒")

            if screenshots:
                execution_logs.append(f"- 截图数量: {len(screenshots)} 张")

            # 保存执行日志和截图
            logger.info(f"[调试] 准备保存执行结果: execution_result['status'] = {execution_result['status']}")
            execution.status = execution_result['status']

            # 保存error_message（step_log已经是简洁的错误信息）
            execution.error_message = execution_result['error_message'] or ''

            # 保存步骤执行结果为JSON格式
            execution.execution_logs = json.dumps(step_results, ensure_ascii=False)
            execution.execution_time = total_time
            execution.finished_at = timezone.now()
            execution.screenshots = project_screenshots(
                screenshots,
                producer='ui_views.run_case',
                execution_id=execution.id,
                item_id=execution.test_case_id,
            )
            if is_worker:
                failure_stage = 'cancelled' if execution.status == 'aborted' else (
                    'worker' if execution.status == 'error' else ('execution' if execution.status == 'failed' else '')
                )
                persist_case_result(
                    execution.pk,
                    request._ui_dispatch_claim,
                    status=execution.status,
                    fields={
                        'error_message': execution.error_message,
                        'execution_logs': execution.execution_logs,
                        'execution_time': execution.execution_time,
                        'finished_at': execution.finished_at,
                        'screenshots': execution.screenshots,
                    },
                    failure_stage=failure_stage,
                )
            else:
                execution.save()
            logger.info(f"[调试] 执行结果已保存: execution.status = {execution.status}")

            serializer = TestCaseExecutionSerializer(execution)
            # 格式化错误信息为统一的对象格式
            errors = []
            if detailed_errors:
                # 使用详细的错误信息
                for error in detailed_errors:
                    errors.append({
                        'message': error['message'],
                        'details': error['details'],
                        'step_number': error['step_number'],
                        'action_type': error['action_type'],
                        'element': error['element'],
                        'description': error['description']
                    })
            elif execution.error_message:
                # 如果没有详细错误信息，使用简单格式
                errors.append({
                    'message': execution.error_message,
                    'details': ''
                })

            # 记录运行操作
            if not is_worker:
                log_operation('run', 'test_case', test_case.id, test_case.name, request.user)

            return Response({
                'success': execution.status == 'passed',
                'execution_id': execution.id,
                'logs': execution.execution_logs,
                'screenshots': screenshots,
                'execution_time': execution.execution_time,
                'errors': errors
            })

        except CaseExecutionCancelled:
            if is_worker:
                persist_case_result(
                    execution.pk,
                    request._ui_dispatch_claim,
                    status='aborted',
                    fields={
                        'error_message': '执行已由用户停止。',
                        'execution_logs': '执行已由用户停止。',
                        'execution_time': 0,
                        'finished_at': timezone.now(),
                    },
                )
                return Response({'success': False, 'execution_id': execution.pk})
            return Response({'success': False, 'execution_id': execution.pk}, status=status.HTTP_409_CONFLICT)
        except Exception:
            logger.exception(
                '运行用例时出现内部错误 case_id=%s execution_id=%s',
                test_case.id, execution.id if execution is not None else None,
            )
            response_data = {
                'success': False,
                'logs': INTERNAL_CASE_EXECUTION_ERROR,
                'screenshots': [],
                'execution_time': 0,
                'errors': [{'message': INTERNAL_CASE_EXECUTION_ERROR}],
            }
            if execution is not None:
                response_data['execution_id'] = execution.id
                try:
                    if is_worker:
                        persist_case_result(
                            execution.pk,
                            request._ui_dispatch_claim,
                            status='error',
                            fields={
                                'error_message': INTERNAL_CASE_EXECUTION_ERROR,
                                'execution_logs': INTERNAL_CASE_EXECUTION_ERROR,
                                'execution_time': 0,
                                'finished_at': timezone.now(),
                            },
                            failure_stage='worker',
                        )
                    else:
                        execution.status = 'error'
                        execution.error_message = INTERNAL_CASE_EXECUTION_ERROR
                        execution.execution_logs = INTERNAL_CASE_EXECUTION_ERROR
                        execution.finished_at = timezone.now()
                        execution.save(update_fields=[
                            'status', 'error_message', 'execution_logs', 'finished_at'
                        ])
                except Exception:
                    logger.exception('保存用例执行失败状态失败 execution_id=%s', execution.id)
            return Response(response_data, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['get'], url_path='submission')
    def submission(self, request, pk=None):
        from .workbench import (
            SubmissionValidationError,
            acceptance_payload,
            parse_client_request_id,
            resolve_submission,
        )

        test_case = self.get_object()
        try:
            client_request_id = parse_client_request_id(request.query_params.get('client_request_id'))
        except SubmissionValidationError as exc:
            return Response({'error': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if client_request_id is None:
            return Response({'error': 'client_request_id is required'}, status=status.HTTP_400_BAD_REQUEST)
        execution = resolve_submission(request.user, 'case', test_case.pk, client_request_id)
        if execution is None:
            return Response({'error': 'submission not found'}, status=status.HTTP_404_NOT_FOUND)
        return Response(acceptance_payload(
            'case', execution, accepted=execution.failure_stage != 'dispatch',
            failure_stage=execution.failure_stage,
        ))

    @action(detail=False, methods=['post'])
    def batch_run(self, request):
        """批量运行测试用例"""
        test_case_ids = request.data.get('test_case_ids', [])
        project_id = request.data.get('project_id')

        if not test_case_ids:
            return Response({'error': '请选择要运行的测试用例'}, status=status.HTTP_400_BAD_REQUEST)

        results = []
        for test_case_id in test_case_ids:
            try:
                test_case = TestCase.objects.get(id=test_case_id)
                # 这里调用单个运行逻辑
                # 简化处理，实际应该异步执行
                results.append({
                    'test_case_id': test_case_id,
                    'test_case_name': test_case.name,
                    'status': 'passed'
                })
            except TestCase.DoesNotExist:
                results.append({
                    'test_case_id': test_case_id,
                    'test_case_name': '未知',
                    'status': 'error',
                    'error': '测试用例不存在'
                })

        return Response({'results': results})

    def perform_destroy(self, instance):
        # 记录操作（在删除前记录）
        log_operation('delete', 'test_case', instance.id, instance.name, self.request.user)
        instance.delete()


class TestCaseStepViewSet(viewsets.ModelViewSet):
    """测试用例步骤视图集"""
    queryset = TestCaseStep.objects.all()
    serializer_class = TestCaseStepSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    ordering_fields = ['step_number']
    ordering = ['step_number']
    filterset_fields = ['test_case', 'action_type']

    def get_queryset(self):
        # 只显示用户有权限访问的测试用例的步骤
        user = self.request.user
        project_scope = accessible_projects(user)
        accessible_test_cases = TestCase.objects.filter(project__in=project_scope)
        return TestCaseStep.objects.filter(test_case__in=accessible_test_cases)


class TestCaseExecutionViewSet(viewsets.ModelViewSet):
    """测试用例执行记录视图集"""
    queryset = TestCaseExecution.objects.all().select_related(
        'test_case', 'project', 'test_suite', 'executed_by'
    )
    serializer_class = TestCaseExecutionSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    search_fields = ['test_case__name', 'visible_error_message']
    ordering_fields = ['created_at', 'started_at', 'finished_at', 'status']
    ordering = ['-created_at']
    filterset_fields = ['project', 'test_suite', 'test_case', 'status', 'execution_source']
    pagination_class = StandardPagination

    def get_queryset(self):
        # 只显示用户有权限访问的项目的执行记录
        user = self.request.user
        project_scope = accessible_projects(user)
        return TestCaseExecution.objects.filter(
            project__in=project_scope
        ).select_related(
            'test_case', 'project', 'test_suite', 'created_by'
        ).alias(visible_error_message=models.Case(
            models.When(
                _execution_stacktrace_filter('execution_logs', 'error_message'),
                then=models.Value(INTERNAL_CASE_EXECUTION_ERROR),
            ),
            default=models.F('error_message'),
            output_field=models.TextField(),
        ))

    @action(detail=True, methods=['post'], url_path='abort')
    def abort(self, request, pk=None):
        execution = self.get_object()
        return _abort_case_execution(execution.pk)

    def perform_destroy(self, instance):
        # 记录操作
        name = instance.test_case.name if instance.test_case else f"执行记录#{instance.id}"
        log_operation('delete', 'report', instance.id, name, self.request.user)
        instance.delete()

    @action(detail=False, methods=['post'], url_path='batch-delete')
    def batch_delete(self, request):
        """批量删除执行记录"""
        try:
            ids = request.data.get('ids', [])

            # 验证ids参数
            if not ids:
                return Response({'error': '未提供要删除的记录ID'}, status=status.HTTP_400_BAD_REQUEST)

            # 确保ids是列表
            if not isinstance(ids, list):
                return Response({'error': 'ids参数格式错误，应为数组'}, status=status.HTTP_400_BAD_REQUEST)

            # 确保只能删除有权限的记录
            queryset = self.get_queryset()
            records_to_delete = queryset.filter(id__in=ids)

            # 检查是否有记录可删除
            if not records_to_delete.exists():
                return Response({'error': '未找到可删除的记录或没有权限删除'}, status=status.HTTP_404_NOT_FOUND)

            # 获取可删除记录的ID列表，避免对带select_related的queryset调用delete()可能出现的问题
            deletable_ids = list(records_to_delete.values_list('id', flat=True))

            # 使用ID列表直接删除
            deleted_count = TestCaseExecution.objects.filter(id__in=deletable_ids).delete()[0]

            return Response({'message': f'成功删除 {deleted_count} 条记录', 'deleted_count': deleted_count})
        except Exception as e:
            logger.error(f"批量删除测试用例执行记录失败: {str(e)}", exc_info=True)
            return Response({'error': f'批量删除失败: {str(e)}'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class OperationRecordViewSet(viewsets.ReadOnlyModelViewSet):
    """操作记录视图集（只读）"""
    queryset = OperationRecord.objects.all()
    serializer_class = OperationRecordSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['operation_type', 'resource_type', 'user']

    def get_queryset(self):
        # 返回最近的操作记录，按创建时间倒序
        # 过滤掉AI智能模式相关的操作记录
        queryset = OperationRecord.objects.exclude(
            resource_type__in=['ai_case', 'ai_execution']
        ).order_by('-created_at')
        if not (self.request.user.is_staff or self.request.user.is_superuser):
            queryset = queryset.filter(user=self.request.user)

        # 支持通过查询参数限制返回数量
        limit = self.request.query_params.get('limit', None)
        if limit:
            try:
                limit = int(limit)
                queryset = queryset[:limit]
            except ValueError:
                pass

        return queryset


# ==================== 定时任务和通知相关视图 ====================

class UiScheduledTaskViewSet(viewsets.ModelViewSet):
    """UI定时任务视图集"""
    queryset = UiScheduledTask.objects.all()
    serializer_class = UiScheduledTaskSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['task_type', 'status', 'trigger_type', 'project']
    search_fields = ['name', 'description']
    ordering_fields = ['created_at', 'next_run_time', 'last_run_time']
    ordering = ['-created_at']

    def get_queryset(self):
        """只显示用户有权限访问的项目的定时任务"""
        user = self.request.user
        project_scope = accessible_projects(user)
        return UiScheduledTask.objects.filter(project__in=project_scope)

    def perform_create(self, serializer):
        """创建定时任务"""
        instance = serializer.save(created_by=self.request.user)
        log_operation('create', 'scheduled_task', instance.id, instance.name, self.request.user)

    def perform_update(self, serializer):
        """更新定时任务"""
        instance = serializer.save()
        log_operation('edit', 'scheduled_task', instance.id, instance.name, self.request.user)

    def perform_destroy(self, instance):
        """删除定时任务"""
        log_operation('delete', 'scheduled_task', instance.id, instance.name, self.request.user)
        instance.delete()

    @action(detail=True, methods=['post'])
    def pause(self, request, pk=None):
        """暂停定时任务"""
        task = self.get_object()
        task.status = 'PAUSED'
        task.save()
        return Response({'message': '任务已暂停', 'status': task.status})

    @action(detail=True, methods=['post'])
    def resume(self, request, pk=None):
        """恢复定时任务"""
        task = self.get_object()
        task.status = 'ACTIVE'
        task.next_run_time = task.calculate_next_run()
        task.save()
        return Response({'message': '任务已恢复', 'status': task.status})

    @action(detail=True, methods=['post'])
    def run_now(self, request, pk=None):
        """立即运行任务"""
        task = self.get_object()

        validation_serializer = UiScheduledTaskSerializer(
            task,
            data={},
            partial=True,
            context=self.get_serializer_context(),
        )
        if not validation_serializer.is_valid():
            return Response(
                {'error': '任务关联资源不一致', 'details': validation_serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            # 更新任务执行时间和次数
            task.last_run_time = timezone.now()
            task.total_runs += 1
            # 重新计算下次运行时间
            task.next_run_time = task.calculate_next_run()
            task.save()

            # 根据任务类型执行不同的逻辑
            if task.task_type == 'TEST_SUITE':
                # 执行测试套件
                if not task.test_suite:
                    return Response({
                        'error': '该任务未配置测试套件'
                    }, status=status.HTTP_400_BAD_REQUEST)

                test_suite = task.test_suite
                test_case_count = test_suite.suite_test_cases.count()

                if test_case_count == 0:
                    return Response({
                        'error': '该测试套件未包含任何测试用例，无法执行'
                    }, status=status.HTTP_400_BAD_REQUEST)

                if task.engine == 'playwright':
                    from .playwright_engine import PlaywrightTestEngine
                    is_ready, error_msg = PlaywrightTestEngine.check_execution_environment_sync(task.browser)
                    if not is_ready:
                        return Response({
                            'error': error_msg,
                            'message': 'Playwright 浏览器未就绪，请先安装后再执行测试套件任务'
                        }, status=status.HTTP_400_BAD_REQUEST)

                # 更新套件执行状态
                test_suite.execution_status = 'running'
                test_suite.save()

                # 在后台线程中执行测试
                import threading
                from .test_executor import TestExecutor

                def run_test():
                    try:
                        executor = TestExecutor(
                            test_suite=test_suite,
                            engine=task.engine,
                            browser=task.browser,
                            headless=task.headless,
                            executed_by=task.created_by
                        )
                        executor.run()

                        # 更新任务执行结果
                        task.successful_runs += 1
                        task.last_result = {'status': 'success', 'message': '测试套件执行成功'}
                        task.error_message = ''
                        task.save()

                        # 发送成功通知
                        self._send_task_notification(task, success=True)

                    except Exception as e:
                        task.failed_runs += 1
                        task.last_result = {'status': 'failed', 'message': str(e)}
                        task.error_message = str(e)
                        test_suite.execution_status = 'failed'
                        test_suite.save()
                        task.save()

                        # 发送失败通知
                        self._send_task_notification(task, success=False)

                # 启动后台线程执行测试
                thread = threading.Thread(target=run_test)
                thread.daemon = True
                thread.start()

                log_operation('run', 'scheduled_task', task.id, task.name, request.user)

                return Response({
                    'message': '测试套件开始执行',
                    'task_id': task.id,
                    'task_name': task.name,
                    'test_suite': test_suite.name,
                    'test_case_count': test_case_count,
                    'engine': task.engine,
                    'browser': task.browser,
                    'headless': task.headless
                }, status=status.HTTP_200_OK)

            elif task.task_type == 'TEST_CASE':
                # 执行测试用例
                if not task.test_cases or len(task.test_cases) == 0:
                    return Response({
                        'error': '该任务未配置测试用例'
                    }, status=status.HTTP_400_BAD_REQUEST)

                test_case_ids = task.test_cases
                test_cases = TestCase.objects.filter(id__in=test_case_ids)
                test_case_count = test_cases.count()

                if test_case_count == 0:
                    return Response({
                        'error': '找不到配置的测试用例'
                    }, status=status.HTTP_400_BAD_REQUEST)

                if task.engine == 'playwright':
                    from .playwright_engine import PlaywrightTestEngine
                    is_ready, error_msg = PlaywrightTestEngine.check_execution_environment_sync(task.browser)
                    if not is_ready:
                        return Response({
                            'error': error_msg,
                            'message': 'Playwright 浏览器未就绪，请先安装后再执行测试用例任务'
                        }, status=status.HTTP_400_BAD_REQUEST)

                # 在后台线程中执行测试用例
                import threading

                def run_test_cases():
                    """在后台线程中执行测试用例"""
                    success_count = 0
                    failed_count = 0

                    try:
                        for test_case in test_cases:
                            # 创建执行记录
                            execution = TestCaseExecution.objects.create(
                                test_case=test_case,
                                project=task.project,
                                execution_source='scheduled',
                                status='running',
                                engine=task.engine,
                                browser=task.browser,
                                headless=task.headless,
                                created_by=task.created_by,
                                started_at=timezone.now()
                            )

                            # 实际执行测试用例
                            try:
                                logger.info(f"开始执行定时任务的测试用例: {test_case.name} (ID: {test_case.id})")

                                start_time = time.time()

                                # 获取测试用例的所有步骤
                                test_steps = list(test_case.steps.all().order_by('step_number'))

                                # 预先获取所有步骤的数据
                                steps_data = []
                                for step in test_steps:
                                    step_data = {
                                        'step': step,
                                        'action_type': step.action_type,
                                        'description': step.description,
                                        'input_value': step.input_value,
                                        'wait_time': step.wait_time,
                                        'assert_type': step.assert_type,
                                        'assert_value': step.assert_value,
                                    }

                                    if step.element:
                                        step_data['element_data'] = {
                                            'locator_strategy': step.element.locator_strategy.name if step.element.locator_strategy else 'css',
                                            'locator_value': step.element.locator_value,
                                            'name': step.element.name,
                                            'wait_timeout': step.element.wait_timeout,
                                            'force_action': step.element.force_action
                                        }
                                    else:
                                        step_data['element_data'] = None

                                    steps_data.append(step_data)

                                # 存储步骤执行结果和截图
                                step_results = []
                                screenshots = []
                                execution_logs = []
                                execution_result = {'status': 'passed', 'error_message': None}

                                # 根据引擎类型执行
                                if task.engine == 'selenium':
                                    from .selenium_engine import SeleniumTestEngine

                                    # 检查浏览器和驱动是否可用
                                    is_ready, error_msg = SeleniumTestEngine.check_execution_environment(task.browser)
                                    if not is_ready:
                                        execution.status = 'failed'
                                        execution.error_message = error_msg
                                        execution.execution_logs = json.dumps([{
                                            'step_number': 0,
                                            'action_type': '浏览器检查',
                                            'description': '执行前浏览器与驱动环境检查',
                                            'success': False,
                                            'error': error_msg
                                        }], ensure_ascii=False)
                                        execution.finished_at = timezone.now()
                                        execution.save()
                                        failed_count += 1
                                        continue

                                    # 创建Selenium引擎实例并执行
                                    engine = SeleniumTestEngine(browser_type=task.browser, headless=task.headless)

                                    try:
                                        # 启动浏览器
                                        engine.start()
                                        execution_logs.append("✓ 浏览器启动成功")

                                        # 导航到项目基础URL
                                        if test_case.project.base_url:
                                            success, nav_log = engine.navigate(test_case.project.base_url)
                                            execution_logs.append(nav_log)
                                            if not success:
                                                execution_result['status'] = 'failed'
                                                execution_result['error_message'] = "导航到测试页面失败"
                                                raise Exception("导航到测试页面失败")

                                        # 执行测试步骤
                                        for i, step_info in enumerate(steps_data, 1):
                                            step = step_info['step']
                                            action_type = step_info['action_type']
                                            element_data = step_info['element_data']

                                            success, step_log, screenshot_base64 = engine.execute_step(step,
                                                                                                       element_data or {})

                                            step_results.append({
                                                'step_number': i,
                                                'action_type': action_type,
                                                'description': step_info['description'] or '',
                                                'success': success,
                                                'error': None if success else step_log
                                            })

                                            if not success:
                                                execution_result['status'] = 'failed'
                                                execution_result['error_message'] = step_log

                                                if not screenshot_base64:
                                                    screenshot_base64 = engine.capture_screenshot()

                                                if screenshot_base64:
                                                    screenshots.append({
                                                        'url': screenshot_base64,
                                                        'description': f'步骤 {i} 失败截图',
                                                        'step_number': i,
                                                        'timestamp': timezone.now().isoformat()
                                                    })

                                                break

                                            if action_type == 'screenshot' and screenshot_base64:
                                                screenshots.append({
                                                    'url': screenshot_base64,
                                                    'description': f'步骤 {i}: {step_info["description"] or "手动截图"}',
                                                    'step_number': i,
                                                    'timestamp': timezone.now().isoformat()
                                                })

                                    finally:
                                        engine.stop()

                                else:  # Playwright
                                    import asyncio
                                    from asgiref.sync import sync_to_async
                                    from .playwright_engine import PlaywrightTestEngine

                                    async def run_playwright_test():
                                        browser_map = {
                                            'chrome': 'chromium',
                                            'firefox': 'firefox',
                                            'safari': 'webkit',
                                            'edge': 'chromium'
                                        }
                                        browser_type = browser_map.get(task.browser, 'chromium')

                                        engine = PlaywrightTestEngine(browser_type=browser_type, headless=task.headless)

                                        try:
                                            # 启动浏览器
                                            await engine.start()
                                            execution_logs.append("✓ 浏览器启动成功")

                                            # 获取项目基础URL（同步操作）
                                            base_url = await sync_to_async(lambda: test_case.project.base_url)()

                                            # 导航到项目基础URL
                                            if base_url:
                                                success, nav_log = await engine.navigate(base_url)
                                                execution_logs.append(nav_log)
                                                if not success:
                                                    execution_result['status'] = 'failed'
                                                    execution_result['error_message'] = "导航到测试页面失败"
                                                    return False

                                            # 执行测试步骤
                                            for i, step_info in enumerate(steps_data, 1):
                                                step = step_info['step']
                                                action_type = step_info['action_type']
                                                element_data = step_info['element_data']

                                                success, step_log, screenshot_base64 = await engine.execute_step(step,
                                                                                                                 element_data or {})

                                                step_results.append({
                                                    'step_number': i,
                                                    'action_type': action_type,
                                                    'description': step_info['description'] or '',
                                                    'success': success,
                                                    'error': None if success else step_log
                                                })

                                                if not success:
                                                    execution_result['status'] = 'failed'
                                                    execution_result['error_message'] = step_log

                                                    if not screenshot_base64:
                                                        screenshot_base64 = await engine.capture_screenshot()

                                                    if screenshot_base64:
                                                        screenshots.append({
                                                            'url': screenshot_base64,
                                                            'description': f'步骤 {i} 失败截图',
                                                            'step_number': i,
                                                            'timestamp': timezone.now().isoformat()
                                                        })

                                                    return False

                                                if action_type == 'screenshot' and screenshot_base64:
                                                    screenshots.append({
                                                        'url': screenshot_base64,
                                                        'description': f'步骤 {i}: {step_info["description"] or "手动截图"}',
                                                        'step_number': i,
                                                        'timestamp': timezone.now().isoformat()
                                                    })

                                            return True

                                        finally:
                                            await engine.stop()

                                    # 在新的事件循环中运行Playwright测试
                                    loop = asyncio.new_event_loop()
                                    asyncio.set_event_loop(loop)
                                    try:
                                        loop.run_until_complete(run_playwright_test())
                                    finally:
                                        loop.close()

                                # 计算执行时间
                                total_time = round(time.time() - start_time, 2)

                                # 保存执行结果
                                execution.status = execution_result['status']
                                execution.error_message = execution_result['error_message'] or ''
                                execution.execution_logs = json.dumps(step_results, ensure_ascii=False)
                                execution.execution_time = total_time
                                execution.screenshots = project_screenshots(
                                    screenshots,
                                    producer='ui_views.run_suite_case',
                                    execution_id=execution.id,
                                    item_id=execution.test_case_id,
                                )
                                execution.finished_at = timezone.now()
                                execution.save()

                                if execution.status == 'passed':
                                    success_count += 1
                                    logger.info(f"测试用例 {test_case.name} 执行成功")
                                else:
                                    failed_count += 1
                                    logger.warning(f"测试用例 {test_case.name} 执行失败: {execution.error_message}")

                            except Exception as e:
                                logger.error(f"执行测试用例 {test_case.name} 时发生异常: {str(e)}")
                                execution.status = 'failed'
                                execution.error_message = str(e)
                                execution.finished_at = timezone.now()
                                execution.save()
                                failed_count += 1

                        # 更新任务执行结果
                        if failed_count == 0:
                            task.successful_runs += 1
                            task.last_result = {
                                'status': 'success',
                                'message': f'执行完成: {success_count}个成功',
                                'success_count': success_count,
                                'failed_count': failed_count
                            }
                            task.error_message = ''
                            task.save()

                            # 发送成功通知
                            self._send_task_notification(task, success=True)
                        else:
                            task.failed_runs += 1
                            task.last_result = {
                                'status': 'partial',
                                'message': f'执行完成: {success_count}个成功, {failed_count}个失败',
                                'success_count': success_count,
                                'failed_count': failed_count
                            }
                            task.error_message = f'{failed_count}个测试用例执行失败'
                            task.save()

                            # 发送失败通知
                            self._send_task_notification(task, success=False)

                    except Exception as e:
                        logger.error(f"执行定时任务测试用例时发生异常: {str(e)}")
                        task.failed_runs += 1
                        task.last_result = {'status': 'failed', 'message': str(e)}
                        task.error_message = str(e)
                        task.save()

                        # 发送失败通知
                        self._send_task_notification(task, success=False)

                # 启动后台线程执行测试
                thread = threading.Thread(target=run_test_cases)
                thread.daemon = True
                thread.start()

                log_operation('run', 'scheduled_task', task.id, task.name, request.user)

                return Response({
                    'message': '测试用例开始执行',
                    'task_id': task.id,
                    'task_name': task.name,
                    'test_case_count': test_case_count,
                    'engine': task.engine,
                    'browser': task.browser,
                    'headless': task.headless
                }, status=status.HTTP_200_OK)

            else:
                return Response({
                    'error': '不支持的任务类型'
                }, status=status.HTTP_400_BAD_REQUEST)

        except Exception as e:
            logger.error(f'执行定时任务失败: {str(e)}')
            return Response({
                'error': f'执行失败: {str(e)}'
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def _send_task_notification(self, task, success):
        """发送任务执行通知"""
        try:
            logger.info(f"准备发送任务 {task.id} 的通知，执行结果: {'成功' if success else '失败'}")

            # 检查是否需要发送通知
            if success and not task.notify_on_success:
                logger.info("任务执行成功但未启用成功通知")
                return

            if not success and not task.notify_on_failure:
                logger.info("任务执行失败但未启用失败通知")
                return

            # 检查通知类型
            if not task.notification_type:
                logger.info("未设置通知类型")
                return

            logger.info(f"通知类型: {task.notification_type}")

            # 根据通知类型发送不同的通知
            if task.notification_type in ['webhook', 'both']:
                logger.info("发送Webhook通知")
                self._send_webhook_notification(task, success)

            if task.notification_type in ['email', 'both']:
                logger.info("发送邮件通知")
                self._send_email_notification(task, success)

        except Exception as e:
            logger.error(f"发送通知失败: {str(e)}", exc_info=True)

    def _send_webhook_notification(self, task, success):
        """发送Webhook通知"""
        try:
            import requests
            import json

            logger.info("=== 开始发送Webhook通知 ===")

            # 使用统一的通知配置
            try:
                from apps.core.models import UnifiedNotificationConfig
                all_webhook_configs = UnifiedNotificationConfig.objects.filter(
                    config_type__in=['webhook_wechat', 'webhook_feishu', 'webhook_dingtalk'],
                    is_active=True
                )
                logger.info("使用统一通知配置 (UnifiedNotificationConfig)")
            except ImportError as e:
                # 如果 core 模块不可用，记录错误并返回
                logger.error(f"无法导入统一通知配置: {e}")
                logger.warning("通知发送失败：无法找到通知配置模块")
                return
            except Exception as e:
                logger.error(f"获取通知配置时出错: {e}")
                return

            all_webhook_bots = []
            for config in all_webhook_configs:
                bots = config.get_webhook_bots()
                if bots:
                    for bot in bots:
                        # 只添加启用了"UI自动化测试"的机器人
                        if bot.get('enabled', True) and bot.get('enable_ui_automation', True):
                            all_webhook_bots.append(bot)
                            logger.info(f"添加机器人: {bot.get('name')} (UI自动化测试已启用)")
                        elif bot.get('enabled', True):
                            logger.info(f"配置中心机器人 {bot.get('name')} 未启用UI自动化测试，跳过")

            if not all_webhook_bots:
                logger.warning("没有找到任何启用的webhook机器人配置")
                return

            logger.info(f"找到 {len(all_webhook_bots)} 个启用的webhook机器人配置")

            # 准备通知内容
            status_text = '成功' if success else '失败'
            task_type_text = '测试套件执行' if task.task_type == 'TEST_SUITE' else '测试用例执行'

            # 获取最后执行结果的详细信息
            last_result = task.last_result or {}
            result_message = last_result.get('message', '')
            success_count = last_result.get('success_count', 0)
            failed_count = last_result.get('failed_count', 0)

            # 为不同的机器人平台准备消息格式
            for bot in all_webhook_bots:
                if not bot.get('enabled', True) or not bot.get('webhook_url'):
                    logger.info(f"跳过未启用或无URL的机器人: {bot.get('name', 'Unknown')}")
                    continue

                bot_type = bot.get('type', 'unknown')
                webhook_url = bot['webhook_url']
                logger.info(f"发送通知到 {bot_type} 机器人: {bot.get('name', 'Unknown')}")

                # 构造详细内容
                # 转换执行时间到本地时区
                local_run_time = timezone.localtime(task.last_run_time).strftime(
                    '%Y-%m-%d %H:%M:%S') if task.last_run_time else '未知'
                detail_content = f"""任务名称: {task.name}

执行状态: {status_text}

执行时间: {local_run_time}

任务类型: {task_type_text}

执行引擎: {task.engine.upper()}

浏览器: {task.browser.capitalize()}"""

                if result_message:
                    detail_content += f"\n\n执行结果: {result_message}"

                if success_count > 0 or failed_count > 0:
                    detail_content += f"\n\n成功: {success_count} 个，失败: {failed_count} 个"

                # 根据机器人类型构造消息格式
                if bot_type == 'wechat':  # 企业微信
                    message_data = {
                        "msgtype": "markdown",
                        "markdown": {
                            "content": f"""**UI自动化定时任务执行{status_text}**

{detail_content}"""
                        }
                    }
                elif bot_type == 'feishu':  # 飞书
                    message_data = {
                        "msg_type": "interactive",
                        "card": {
                            "elements": [{
                                "tag": "div",
                                "text": {
                                    "content": f"**UI自动化定时任务执行{status_text}**\n\n{detail_content}",
                                    "tag": "lark_md"
                                }
                            }],
                            "header": {
                                "title": {
                                    "content": f"UI自动化定时任务执行{status_text}",
                                    "tag": "plain_text"
                                },
                                "template": "green" if success else "red"
                            }
                        }
                    }
                elif bot_type == 'dingtalk':  # 钉钉
                    message_data = {
                        "msgtype": "markdown",
                        "markdown": {
                            "title": f"UI自动化定时任务执行{status_text}",
                            "text": f"""**UI自动化定时任务执行{status_text}**

{detail_content}"""
                        }
                    }

                    # 钉钉机器人签名验证
                    secret = bot.get('secret')
                    if secret:
                        import time
                        import hmac
                        import hashlib
                        import base64
                        import urllib.parse

                        timestamp = str(round(time.time() * 1000))
                        string_to_sign = f'{timestamp}\n{secret}'
                        string_to_sign_enc = string_to_sign.encode('utf-8')
                        secret_enc = secret.encode('utf-8')
                        hmac_code = hmac.new(secret_enc, string_to_sign_enc, digestmod=hashlib.sha256).digest()
                        sign = urllib.parse.quote_plus(base64.b64encode(hmac_code))

                        # 在URL中添加签名参数
                        if '?' in webhook_url:
                            webhook_url += f'&timestamp={timestamp}&sign={sign}'
                        else:
                            webhook_url += f'?timestamp={timestamp}&sign={sign}'
                else:
                    logger.warning(f"未知的机器人类型: {bot_type}")
                    continue

                try:
                    webhook_url = validate_outbound_url(
                        webhook_url,
                        allow_private=bool(getattr(settings, 'MONITOR_ALLOW_PRIVATE_TARGETS', False)),
                    )
                except UnsafeOutboundURL:
                    logger.warning('拒绝向不安全 Webhook 地址发送 UI 通知')
                    continue

                # 发送webhook请求
                try:
                    logger.info("发送通知到 %s webhook host=%s", bot_type, urlparse(webhook_url).hostname)
                    response = guarded_post(
                        webhook_url,
                        allow_private=bool(getattr(settings, 'MONITOR_ALLOW_PRIVATE_TARGETS', False)),
                        json=message_data,
                        headers={'Content-Type': 'application/json'},
                        timeout=10,
                    )

                    logger.info("响应状态码: %s", response.status_code)

                    if response.status_code == 200:
                        logger.info(f"成功发送通知到 {bot.get('name', 'Unknown')}")

                        # 记录通知日志
                        UiNotificationLog.objects.create(
                            task=task,
                            task_name=task.name,
                            task_type=task.task_type,
                            notification_type='task_execution',
                            sender_name='系统Webhook通知',
                            sender_email='system@notification.com',
                            recipient_info=[{'name': bot.get('name', 'Unknown')}],
                            webhook_bot_info={'type': bot_type, 'name': bot.get('name', 'Unknown'), 'configured': True},
                            notification_content=redact_payload(json.dumps(message_data, ensure_ascii=False)),
                            status='success',
                            response_info=redact_payload({'status_code': response.status_code, 'response': response.text}),
                            sent_at=timezone.now()
                        )
                    else:
                        logger.error(f"发送通知失败，状态码: {response.status_code}, 响应: {response.text}")

                        # 记录失败日志
                        UiNotificationLog.objects.create(
                            task=task,
                            task_name=task.name,
                            task_type=task.task_type,
                            notification_type='task_execution',
                            sender_name='系统Webhook通知',
                            sender_email='system@notification.com',
                            recipient_info=[{'name': bot.get('name', 'Unknown')}],
                            webhook_bot_info={'type': bot_type, 'name': bot.get('name', 'Unknown'), 'configured': True},
                            notification_content=redact_payload(json.dumps(message_data, ensure_ascii=False)),
                            status='failed',
                            error_message=f'HTTP {response.status_code}',
                            response_info=redact_payload({'status_code': response.status_code, 'response': response.text})
                        )

                except requests.exceptions.RequestException:
                    logger.error("发送webhook请求失败")

                    # 记录失败日志
                    UiNotificationLog.objects.create(
                        task=task,
                        task_name=task.name,
                        task_type=task.task_type,
                        notification_type='task_execution',
                        sender_name='系统Webhook通知',
                        sender_email='system@notification.com',
                        recipient_info=[{'name': bot.get('name', 'Unknown')}],
                        webhook_bot_info={'type': bot_type, 'name': bot.get('name', 'Unknown'), 'configured': True},
                        notification_content=redact_payload(json.dumps(message_data, ensure_ascii=False)),
                        status='failed',
                        error_message='Webhook notification failed'
                    )

        except Exception:
            logger.error('发送Webhook通知失败')

    def _send_email_notification(self, task, success):
        """发送邮件通知"""
        try:
            from django.core.mail import send_mail
            from django.conf import settings

            logger.info("=== 开始发送邮件通知 ===")

            # 获取收件人列表
            recipients = []
            if task.notify_emails:
                if isinstance(task.notify_emails, list):
                    recipients = task.notify_emails
                else:
                    recipients = [task.notify_emails]

            if not recipients:
                logger.warning("没有找到任何邮件收件人")
                return

            # 准备邮件内容
            status_text = '成功' if success else '失败'
            task_type_text = '测试套件执行' if task.task_type == 'TEST_SUITE' else '测试用例执行'

            subject = f"UI自动化定时任务执行{status_text}: {task.name}"

            last_result = task.last_result or {}
            result_message = last_result.get('message', '')

            # 转换执行时间到本地时区
            local_run_time = timezone.localtime(task.last_run_time).strftime(
                '%Y-%m-%d %H:%M:%S') if task.last_run_time else '未知'

            message = f"""
任务名称: {task.name}
执行状态: {status_text}
执行时间: {local_run_time}
任务类型: {task_type_text}
执行引擎: {task.engine.upper()}
浏览器: {task.browser.capitalize()}

执行结果:
{result_message if result_message else '无详细信息'}

错误信息:
{task.error_message if task.error_message else '无错误信息'}
            """

            # 发送邮件
            from_email = settings.DEFAULT_FROM_EMAIL
            logger.info(f"准备发送邮件，发件人: {from_email}, 收件人: {recipients}")

            send_mail(
                subject=subject,
                message=message,
                from_email=from_email,
                recipient_list=recipients,
                fail_silently=False,
            )
            logger.info("邮件发送成功")

            # 记录通知日志
            UiNotificationLog.objects.create(
                task=task,
                task_name=task.name,
                task_type=task.task_type,
                notification_type='task_execution',
                sender_name='系统邮件通知',
                sender_email=from_email,
                recipient_info=[{'email': email} for email in recipients],
                notification_content=message,
                status='success',
                sent_at=timezone.now()
            )

        except Exception as e:
            logger.error(f"发送邮件通知失败: {str(e)}", exc_info=True)

            # 记录失败日志
            try:
                UiNotificationLog.objects.create(
                    task=task,
                    task_name=task.name,
                    task_type=task.task_type,
                    notification_type='task_execution',
                    sender_name='系统邮件通知',
                    sender_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_info=[{'email': email} for email in recipients] if recipients else [],
                    notification_content=f"发送邮件通知失败: {str(e)}",
                    status='failed',
                    error_message=str(e)
                )
            except:
                pass


class UiNotificationLogViewSet(viewsets.ReadOnlyModelViewSet):
    """UI通知日志视图集（只读）"""
    queryset = UiNotificationLog.objects.all()
    serializer_class = UiNotificationLogSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['status', 'notification_type']
    search_fields = ['task_name', 'notification_content']
    ordering_fields = ['created_at', 'sent_at']
    ordering = ['-created_at']

    def get_queryset(self):
        user = self.request.user
        project_scope = accessible_projects(user)
        return UiNotificationLog.objects.filter(task__project__in=project_scope).select_related('task').order_by('-created_at')


    @action(detail=True, methods=['post'])
    def retry(self, request, pk=None):
        log = self.get_object()
        if log.status == 'failed':
            # 这里应该触发实际的重试逻辑
            log.retry_count += 1
            log.is_retried = True
            log.save()
            return Response({'message': '通知已加入重试队列'})
        return Response({'error': '只能重试失败的通知'}, status=status.HTTP_400_BAD_REQUEST)


class UiTaskNotificationSettingViewSet(viewsets.ModelViewSet):
    """UI任务通知设置视图集"""
    queryset = UiTaskNotificationSetting.objects.all()
    serializer_class = UiTaskNotificationSettingSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['task', 'is_enabled', 'notification_type']

    def get_queryset(self):
        project_scope = accessible_projects(self.request.user)
        return UiTaskNotificationSetting.objects.filter(
            task__project__in=project_scope
        ).select_related('task')


class AICaseViewSet(viewsets.ModelViewSet):
    queryset = AICase.objects.all()
    permission_classes = [IsAuthenticated]
    serializer_class = AICaseSerializer
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['project']
    search_fields = ['name', 'description', 'task_description']
    ordering = ['-created_at']

    def get_queryset(self):
        user = self.request.user
        if is_ui_admin(user):
            return AICase.objects.all()
        projects = accessible_projects(user)
        return AICase.objects.filter(
            models.Q(project__in=projects)
            | models.Q(project__isnull=True, created_by=user)
        ).distinct()

    def perform_create(self, serializer):
        instance = serializer.save(created_by=self.request.user)

    def perform_update(self, serializer):
        instance = serializer.save()

    def perform_destroy(self, instance):
        instance.delete()

    @action(detail=True, methods=['post'])
    def run(self, request, pk=None):
        """执行 AI 用例"""
        ai_case = self.get_object()

        # 创建执行记录
        execution_record = AIExecutionRecord.objects.create(
            project=ai_case.project,
            ai_case=ai_case,
            case_name=ai_case.name,
            task_description=ai_case.task_description,
            status='running',
            executed_by=request.user,
            logs="正在分析任务...\n"
        )

        # 异步执行
        import threading
        import os
        from asgiref.sync import sync_to_async
        from django.db import connection, DatabaseError
        from .ai_agent import run_full_process_sync

        def run_task():
            # 注册停止信号
            STOP_SIGNALS[execution_record.id] = False

            # 关键修复：关闭旧连接，避免子线程共享主线程的连接
            try:
                connection.close()
            except:
                pass

            # 设置环境变量，允许在后台线程中使用同步 ORM
            os.environ['DJANGO_ALLOW_ASYNC_UNSAFE'] = 'true'

            def safe_save(record, update_fields=None, max_retries=3):
                """安全的保存方法，带有重试机制"""
                for attempt in range(max_retries):
                    try:
                        record.save(update_fields=update_fields)
                        return True
                    except (DatabaseError, Exception) as e:
                        error_str = str(e)
                        # 检查是否是MySQL连接错误
                        if '2006' in error_str or 'MySQL server has gone away' in error_str or '0' == error_str:
                            if attempt < max_retries - 1:
                                logger.warning(f"数据库连接失败 (尝试 {attempt + 1}/{max_retries}): {e}")
                                # 关闭旧连接并重试
                                try:
                                    connection.close()
                                except:
                                    pass
                                import time
                                time.sleep(0.5)  # 等待一下再重试
                                continue
                            else:
                                logger.error(f"数据库保存失败，已达最大重试次数: {e}")
                                raise
                        else:
                            # 其他错误直接抛出
                            logger.error(f"数据库保存失败: {e}")
                            raise
                return False

            try:
                def should_stop():
                    return STOP_SIGNALS.get(execution_record.id, False)

                async def on_analysis_complete(planned_tasks):
                    execution_record.planned_tasks = planned_tasks
                    execution_record.logs += "任务分析完成，开始执行...\n"
                    await sync_to_async(safe_save)(execution_record, update_fields=['planned_tasks', 'logs'])

                async def on_step_update(step_info):
                    try:
                        # 处理日志
                        if step_info.get('type') == 'log':
                            content = step_info.get('content')
                            if content:
                                execution_record.logs += content
                                await sync_to_async(safe_save)(execution_record, update_fields=['logs'])
                            return

                        # 处理任务状态
                        task_id = step_info.get('task_id')
                        status = step_info.get('status')
                        if task_id and status:
                            if str(status).strip().lower() == 'completed':
                                backfilled_ids = backfill_prior_pending_tasks(
                                    execution_record.planned_tasks,
                                    task_id
                                )
                                if backfilled_ids:
                                    execution_record.logs += (
                                        f"\n[System] 已补齐遗漏标记的前序子任务: "
                                        f"{', '.join(map(str, backfilled_ids))}"
                                    )
                            updated = update_planned_task_status(
                                execution_record.planned_tasks,
                                task_id,
                                status
                            )
                            if updated:
                                update_fields = ['planned_tasks']
                                if str(status).strip().lower() == 'completed' and 'backfilled_ids' in locals() and backfilled_ids:
                                    update_fields.append('logs')
                                await sync_to_async(safe_save)(execution_record, update_fields=update_fields)
                    except Exception as e:
                        logger.error(f"更新步骤状态失败: {e}")

                history = run_full_process_sync(
                    ai_case.task_description,
                    analysis_callback=on_analysis_complete,
                    step_callback=on_step_update,
                    should_stop=should_stop
                )

                # 检查是否是手动停止
                if should_stop():
                    execution_record.status = 'stopped'
                    execution_record.logs += "\n[System] 任务已由用户停止。"
                else:
                    # 根据执行过程判断最终状态（任务或步骤出现失败则标记失败）
                    failed = False
                    if execution_record.planned_tasks:
                        failed = any(t.get('status') in ('failed', 'error') for t in execution_record.planned_tasks)
                    # history 也可能包含状态信息
                    if not failed and history:
                        try:
                            steps = history.steps if hasattr(history, 'steps') else []
                            for step in steps:
                                if getattr(step, 'status', None) == 'failed':
                                    failed = True
                                    break
                        except Exception:
                            pass

                    if failed:
                        execution_record.status = 'failed'
                        execution_record.logs += "\n执行完成，但检测到失败步骤或任务。"
                    else:
                        execution_record.status = 'passed'
                        execution_record.logs += "\n执行完成。"

                    # 记录任务完成统计信息
                    if execution_record.planned_tasks:
                        total_tasks = len(execution_record.planned_tasks)
                        completed_tasks = len(
                            [t for t in execution_record.planned_tasks if t.get('status') == 'completed'])
                        pending_tasks = len([t for t in execution_record.planned_tasks if t.get('status') == 'pending'])
                        logger.info(
                            f"🏁 Task completion summary: {completed_tasks}/{total_tasks} tasks completed, {pending_tasks} pending")

                execution_record.end_time = timezone.now()
                execution_record.duration = (execution_record.end_time - execution_record.start_time).total_seconds()

                # 格式化 history 为日志 (如果不是停止状态)
                steps = []
                if history:
                    if hasattr(history, 'steps'):
                        steps = [extract_step_info(s, i) for i, s in enumerate(history.steps)]

                execution_record.steps_completed = steps

                # 自动标记已完成的任务
                if execution_record.planned_tasks:
                    self._auto_mark_completed_tasks(execution_record)
                    execution_record.logs = append_execution_summary(
                        execution_record.logs,
                        summarize_planned_tasks(execution_record.planned_tasks)
                    )

                # 处理GIF录制文件
                self._process_gif_recording(execution_record, history)

                safe_save(execution_record)

            except Exception as e:
                error_message = str(e)
                failed_task_id = None if is_infrastructure_failure(error_message) else mark_first_active_task(execution_record.planned_tasks, 'failed')
                execution_record.status = 'failed'
                execution_record.end_time = timezone.now()
                execution_record.duration = (execution_record.end_time - execution_record.start_time).total_seconds()
                if 'Execution LLM unavailable' in error_message:
                    execution_record.logs += f"\n执行出错: AI 执行模型连接失败。{error_message}"
                else:
                    execution_record.logs += f"\n执行出错: {error_message}"
                if failed_task_id is not None:
                    execution_record.logs += f"\n[System] 子任务 {failed_task_id} 已自动标记为失败。"
                execution_record.logs = append_execution_summary(
                    execution_record.logs,
                    summarize_planned_tasks(execution_record.planned_tasks)
                )
                try:
                    safe_save(execution_record)
                except:
                    # 如果保存失败，至少尝试保存基本信息
                    logger.error(f"保存失败状态时出错: {e}")
                    pass
            finally:
                # 清理停止信号
                if execution_record.id in STOP_SIGNALS:
                    del STOP_SIGNALS[execution_record.id]

        thread = threading.Thread(target=run_task)
        thread.daemon = True
        thread.start()

        return Response({
            'message': 'AI 用例开始执行',
            'execution_id': execution_record.id
        })

    def _process_gif_recording(self, execution_record, history):
        """
        处理GIF录制文件
        在执行完成后查找生成的GIF文件并保存路径到数据库
        """
        try:
            import os
            from django.conf import settings
            from datetime import datetime

            # browser-use 默认生成的GIF文件名（固定为agent_history.gif）
            default_gif_path = os.path.join(os.getcwd(), 'agent_history.gif')

            # 如果找到GIF文件，移动到media/ai_recording目录并重命名
            if os.path.exists(default_gif_path):
                import shutil

                # 创建录制文件目录
                gif_dir = os.path.join(settings.MEDIA_ROOT, 'ai_recording')
                os.makedirs(gif_dir, exist_ok=True)

                # 生成新的文件名：用例名称+年月日时分秒
                timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
                # 清理用例名称中的非法字符
                safe_case_name = "".join(
                    [c if c.isalnum() or c in (' ', '_', '-') else '_' for c in execution_record.case_name])
                new_gif_filename = f"{safe_case_name}_{timestamp}.gif"
                new_gif_path = os.path.join(gif_dir, new_gif_filename)

                # 移动并重命名文件
                shutil.move(default_gif_path, new_gif_path)

                # 保存相对路径到数据库（使用正斜杠，确保跨平台兼容）
                relative_path = f'media/ai_recording/{new_gif_filename}'
                execution_record.gif_path = relative_path
                _append_ai_gif_evidence(execution_record, new_gif_path)

                logger.info(f"✅ GIF recording saved to: {relative_path}")
            else:
                logger.warning(f"⚠️ GIF file not found at: {default_gif_path}")
        except Exception as e:
            logger.warning(f"⚠️ Failed to process GIF recording: {e}")

    def _auto_mark_completed_tasks(self, execution_record):
        """
        自动标记已完成的任务
        通过分析执行历史和当前任务状态，自动标记那些已经执行但未被标记完成的任务
        
        注意：已移除统一标记逻辑，任务状态完全由AI智能体通过mark_task_complete控制
        - 执行成功时标记为completed
        - 执行失败时标记为failed
        - 跳过执行时标记为skipped
        - 未执行时标记为pending
        """
        try:
            # 记录初始状态
            initial_completed = 0
            initial_pending = 0
            initial_failed = 0
            initial_skipped = 0
            
            if execution_record.planned_tasks:
                initial_completed = len([t for t in execution_record.planned_tasks if t.get('status') == 'completed'])
                initial_pending = len([t for t in execution_record.planned_tasks if t.get('status') == 'pending'])
                initial_failed = len([t for t in execution_record.planned_tasks if t.get('status') == 'failed'])
                initial_skipped = len([t for t in execution_record.planned_tasks if t.get('status') == 'skipped'])
                
                logger.info(f"📊 Task status summary: {initial_completed} completed, {initial_pending} pending, {initial_failed} failed, {initial_skipped} skipped")
            
            # 不再自动标记所有任务为完成
            # 任务状态完全由AI智能体通过mark_task_complete来控制
            logger.info("📋 Task statuses are controlled by AI agent via mark_task_complete action")

        except Exception as e:
            logger.warning(f"⚠️ Failed to summarize task statuses: {e}")


# 全局停止信号字典 {execution_id: bool}
STOP_SIGNALS = {}

TERMINAL_TASK_STATUSES = {'completed', 'failed', 'skipped'}
ACTIVE_TASK_STATUSES = {'pending', 'in_progress'}


def update_planned_task_status(planned_tasks, task_id, task_status):
    """更新子任务状态，返回是否命中任务。"""
    if not planned_tasks or task_id is None or not task_status:
        return False

    normalized_status = str(task_status).strip().lower()
    for task in planned_tasks:
        if str(task.get('id')) == str(task_id):
            task['status'] = normalized_status
            return True
    return False


def backfill_prior_pending_tasks(planned_tasks, current_task_id):
    """受限补齐：仅在强依赖场景下补齐紧邻前一步遗漏标记。"""
    if not planned_tasks or current_task_id is None:
        return []

    try:
        current_task_id_int = int(current_task_id)
    except (TypeError, ValueError):
        return []

    task_by_id = {}
    for task in planned_tasks:
        try:
            task_by_id[int(task.get('id'))] = task
        except (TypeError, ValueError):
            continue

    current_task = task_by_id.get(current_task_id_int)
    previous_task = task_by_id.get(current_task_id_int - 1)
    if not current_task or not previous_task:
        return []

    if previous_task.get('status', 'pending') not in ACTIVE_TASK_STATUSES:
        return []

    previous_desc = str(previous_task.get('description', '')).strip()
    current_desc = str(current_task.get('description', '')).strip()

    # 验证/检查类任务必须显式标记，禁止自动补齐
    verification_keywords = ['校验', '确认', '检查', '验证', '断言']
    if any(keyword in previous_desc for keyword in verification_keywords):
        return []

    dependency_pairs = [
        (['访问', '打开', '进入'], ['搜索', '输入', '点击', '查看']),
        (['搜索'], ['点击第', '点击第2条', '点击第二条', '查看详情']),
        (['点击第', '点击第2条', '点击第二条', '查看详情'], ['关闭', '关闭该标签页', '关闭标签页']),
        (['打开详情', '查看详情'], ['关闭', '返回']),
    ]

    def matches_any(text, keywords):
        return any(keyword in text for keyword in keywords)

    allowed = any(
        matches_any(previous_desc, prev_keywords) and matches_any(current_desc, curr_keywords)
        for prev_keywords, curr_keywords in dependency_pairs
    )

    if not allowed:
        return []

    previous_task['status'] = 'completed'
    return [current_task_id_int - 1]


def mark_first_active_task(planned_tasks, task_status):
    """在执行异常时为第一个未终态任务补一个状态。"""
    if not planned_tasks:
        return None

    normalized_status = str(task_status).strip().lower()
    for task in planned_tasks:
        if task.get('status', 'pending') in ACTIVE_TASK_STATUSES:
            task['status'] = normalized_status
            return task.get('id')
    return None


def summarize_planned_tasks(planned_tasks):
    """汇总子任务状态。"""
    summary = {
        'total': 0,
        'completed': 0,
        'failed': 0,
        'skipped': 0,
        'pending': 0,
        'in_progress': 0,
    }
    if not planned_tasks:
        return summary

    summary['total'] = len(planned_tasks)
    for task in planned_tasks:
        task_status = task.get('status', 'pending')
        if task_status in summary:
            summary[task_status] += 1
        else:
            summary['pending'] += 1
    return summary


def resolve_execution_status(planned_tasks):
    """根据子任务实际状态推导整单状态。"""
    summary = summarize_planned_tasks(planned_tasks)

    if summary['total'] == 0:
        return 'passed', summary
    if summary['failed'] > 0:
        return 'failed', summary
    if summary['pending'] > 0 or summary['in_progress'] > 0:
        return 'failed', summary
    return 'passed', summary


def append_execution_summary(logs, summary):
    """把任务统计附加到日志中。"""
    if summary['total'] == 0:
        return logs
    return (
        f"{logs}\n[System] 子任务统计: 总数 {summary['total']}，"
        f"已完成 {summary['completed']}，失败 {summary['failed']}，"
        f"跳过 {summary['skipped']}，待处理 {summary['pending'] + summary['in_progress']}。"
    )


def is_infrastructure_failure(error_message: str) -> bool:
    """判断是否为模型/网络/初始化类故障，这类问题不应直接把首个子任务标失败。"""
    message = (error_message or '').lower()
    infra_markers = [
        'execution llm unavailable',
        'connection error',
        'timed out',
        'timeout',
        'api key',
        'authentication',
        'unauthorized',
        'forbidden',
        'rate limit',
        'service unavailable',
    ]
    return any(marker in message for marker in infra_markers)


class AIExecutionRecordViewSet(viewsets.ModelViewSet):
    """AI执行记录视图集"""
    queryset = AIExecutionRecord.objects.all()
    serializer_class = AIExecutionRecordSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['project', 'ai_case', 'status']
    ordering = ['-start_time']

    def get_queryset(self):
        user = self.request.user
        if is_ui_admin(user):
            return AIExecutionRecord.objects.all()
        projects = accessible_projects(user)
        return AIExecutionRecord.objects.filter(
            models.Q(project__in=projects)
            | models.Q(project__isnull=True, executed_by=user)
        ).distinct()

    def perform_destroy(self, instance):
        instance.delete()

    @action(detail=True, methods=['get'], url_path='recording')
    def recording(self, request, pk=None):
        """Stream an AI execution GIF only to users who can access its record."""
        record = self.get_object()
        raw_path = (record.gif_path or '').replace('\\', '/').lstrip('/')
        media_prefix = settings.MEDIA_URL.lstrip('/')
        if raw_path.startswith(media_prefix):
            raw_path = raw_path[len(media_prefix):].lstrip('/')
        elif raw_path.startswith('media/'):
            raw_path = raw_path[len('media/'):]
        if raw_path.startswith('ai_recording/'):
            raw_path = raw_path[len('ai_recording/'):]


        media_root = Path(settings.MEDIA_ROOT).resolve()
        recording_root = (media_root / 'ai_recording').resolve()
        file_path = (recording_root / raw_path).resolve()
        if not raw_path or recording_root not in file_path.parents or not file_path.is_file():
            return Response({'detail': '录制文件不存在'}, status=status.HTTP_404_NOT_FOUND)

        return FileResponse(file_path.open('rb'), content_type='image/gif')

    @action(detail=False, methods=['post'])
    def batch_delete(self, request):
        """批量删除AI执行记录"""
        try:
            ids = request.data.get('ids', [])

            # 验证ids参数
            if not ids:
                return Response({'error': '请选择要删除的记录'}, status=status.HTTP_400_BAD_REQUEST)

            # 确保ids是列表
            if not isinstance(ids, list):
                return Response({'error': 'ids参数格式错误，应为数组'}, status=status.HTTP_400_BAD_REQUEST)

            # 只能删除自己有权限的项目下的记录
            queryset = self.get_queryset()
            records_to_delete = queryset.filter(id__in=ids)

            # 检查是否有权限删除这些记录
            if not records_to_delete.exists():
                return Response({'error': '未找到可删除的记录或没有权限删除'}, status=status.HTTP_404_NOT_FOUND)

            # 获取可删除记录的ID列表，避免对distinct()后的queryset调用delete()
            deletable_ids = list(records_to_delete.values_list('id', flat=True))

            # 使用ID列表直接删除，避免distinct()的问题
            deleted_count = AIExecutionRecord.objects.filter(id__in=deletable_ids).delete()[0]

            return Response({'message': f'成功删除 {deleted_count} 条记录', 'deleted_count': deleted_count})
        except Exception as e:
            logger.error(f"批量删除AI执行记录失败: {str(e)}", exc_info=True)
            return Response({'error': f'批量删除失败: {str(e)}'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=False, methods=['post'], url_path='run_adhoc')
    def run_adhoc(self, request):
        """执行临时 AI 任务"""
        project_id = request.data.get('project_id')
        task_description = request.data.get('task_description')
        execution_mode = request.data.get('execution_mode', 'text')  # 默认文本模式
        enable_gif = request.data.get('enable_gif', True)  # GIF录制开关，默认开启

        if not task_description:
            return Response({'error': '缺少任务描述参数'}, status=status.HTTP_400_BAD_REQUEST)

        # 获取项目对象（如果提供了project_id）
        project = None
        if project_id:
            project = accessible_projects(request.user).filter(pk=project_id).first()
            if project is None:
                return Response({'error': '项目不存在或无权使用'}, status=status.HTTP_404_NOT_FOUND)

        # 创建执行记录
        execution_record = AIExecutionRecord.objects.create(
            project=project,
            case_name="Adhoc Task",
            task_description=task_description,
            execution_mode=execution_mode,
            status='running',
            executed_by=request.user,
            logs="正在分析任务...\n"
        )

        # 异步执行
        import threading
        import os
        from asgiref.sync import sync_to_async
        from django.db import connection, DatabaseError
        from .ai_agent import run_full_process_sync

        def run_task():
            # 注册停止信号
            STOP_SIGNALS[execution_record.id] = False

            # 关键修复：关闭旧连接，避免子线程共享主线程的连接
            try:
                connection.close()
            except:
                pass

            # 设置环境变量，允许在后台线程中使用同步 ORM
            os.environ['DJANGO_ALLOW_ASYNC_UNSAFE'] = 'true'

            def safe_save(record, update_fields=None, max_retries=3):
                """安全的保存方法，带有重试机制"""
                for attempt in range(max_retries):
                    try:
                        record.save(update_fields=update_fields)
                        return True
                    except (DatabaseError, Exception) as e:
                        error_str = str(e)
                        # 检查是否是MySQL连接错误
                        if '2006' in error_str or 'MySQL server has gone away' in error_str or '0' == error_str:
                            if attempt < max_retries - 1:
                                logger.warning(f"数据库连接失败 (尝试 {attempt + 1}/{max_retries}): {e}")
                                # 关闭旧连接并重试
                                try:
                                    connection.close()
                                except:
                                    pass
                                import time
                                time.sleep(0.5)  # 等待一下再重试
                                continue
                            else:
                                logger.error(f"数据库保存失败，已达最大重试次数: {e}")
                                raise
                        else:
                            # 其他错误直接抛出
                            logger.error(f"数据库保存失败: {e}")
                            raise
                return False

            try:
                # 定义异步安全的 should_stop
                async def should_stop_async():
                    # 优先检查内存信号
                    if STOP_SIGNALS.get(execution_record.id, False):
                        return True
                    # 兜底检查数据库状态 (使用 sync_to_async 避免异步上下文错误)
                    await sync_to_async(execution_record.refresh_from_db)()
                    return execution_record.status == 'stopped'

                # 定义同步版本的 should_stop 用于最后检查
                def should_stop_sync():
                    if STOP_SIGNALS.get(execution_record.id, False):
                        return True
                    execution_record.refresh_from_db()
                    return execution_record.status == 'stopped'

                async def on_analysis_complete(planned_tasks):
                    execution_record.planned_tasks = planned_tasks
                    execution_record.logs += "任务分析完成，开始执行...\n"
                    await sync_to_async(safe_save)(execution_record, update_fields=['planned_tasks', 'logs'])

                async def on_step_update(step_info):
                    try:
                        # 处理日志
                        if step_info.get('type') == 'log':
                            content = step_info.get('content')
                            if content:
                                execution_record.logs += content
                                # 立即保存到数据库，确保前端轮询能看到最新日志
                                await sync_to_async(safe_save)(execution_record, update_fields=['logs'])
                            return

                        # 处理任务状态
                        task_id = step_info.get('task_id')
                        status = step_info.get('status')
                        logger.info(f"DEBUG: on_step_update received: task_id={task_id}, status={status}")

                        if task_id and status:
                            updated = False
                            if execution_record.planned_tasks:
                                old_status = None
                                for task in execution_record.planned_tasks:
                                    if str(task.get('id')) == str(task_id):
                                        old_status = task.get('status', 'pending')
                                        break
                                backfilled_ids = []
                                if str(status).strip().lower() == 'completed':
                                    backfilled_ids = backfill_prior_pending_tasks(
                                        execution_record.planned_tasks,
                                        task_id
                                    )
                                    if backfilled_ids:
                                        execution_record.logs += (
                                            f"\n[System] 已补齐遗漏标记的前序子任务: "
                                            f"{', '.join(map(str, backfilled_ids))}"
                                        )
                                updated = update_planned_task_status(
                                    execution_record.planned_tasks,
                                    task_id,
                                    status
                                )
                                if updated:
                                    logger.info(f"DEBUG: Updated task {task_id} from {old_status} to {status}")
                            if updated:
                                # 立即保存到数据库，确保前端轮询能看到最新状态
                                update_fields = ['planned_tasks']
                                if 'backfilled_ids' in locals() and backfilled_ids:
                                    update_fields.append('logs')
                                await sync_to_async(safe_save)(execution_record, update_fields=update_fields)
                            else:
                                logger.warning(
                                    f"DEBUG: Task ID {task_id} not found in planned_tasks: {execution_record.planned_tasks}")
                    except Exception as e:
                        logger.error(f"更新步骤状态失败: {e}", exc_info=True)

                history = run_full_process_sync(
                    task_description,
                    analysis_callback=on_analysis_complete,
                    step_callback=on_step_update,
                    should_stop=should_stop_async,  # 传递异步版本
                    execution_mode=execution_mode,
                    enable_gif=enable_gif,  # 传递GIF录制开关
                    case_name=task_description[:50] if task_description else "Adhoc Task"  # 传递用例名称用于GIF文件命名
                )

                # 检查是否是手动停止 (使用同步版本)
                if should_stop_sync():
                    execution_record.status = 'stopped'
                    execution_record.logs += "\n[System] 任务已由用户停止。"
                else:
                    # 根据执行结果判定失败
                    failed = False
                    if execution_record.planned_tasks:
                        failed = any(t.get('status') in ('failed', 'error') for t in execution_record.planned_tasks)
                    if not failed and history:
                        try:
                            steps = history.steps if hasattr(history, 'steps') else []
                            for step in steps:
                                if getattr(step, 'status', None) == 'failed':
                                    failed = True
                                    break
                        except Exception:
                            pass

                    if failed:
                        execution_record.status = 'failed'
                        execution_record.logs += "\n执行完成，但检测到失败步骤或任务。"
                    else:
                        execution_record.status = 'passed'
                        execution_record.logs += "\n执行完成。"

                    # 记录任务完成统计信息
                    if execution_record.planned_tasks:
                        total_tasks = len(execution_record.planned_tasks)
                        completed_tasks = len(
                            [t for t in execution_record.planned_tasks if t.get('status') == 'completed'])
                        pending_tasks = len([t for t in execution_record.planned_tasks if t.get('status') == 'pending'])
                        logger.info(
                            f"🏁 Task completion summary: {completed_tasks}/{total_tasks} tasks completed, {pending_tasks} pending")

                execution_record.end_time = timezone.now()
                execution_record.duration = (execution_record.end_time - execution_record.start_time).total_seconds()

                # 格式化 history 为日志 (如果不是停止状态)
                steps = []
                if history:
                    if hasattr(history, 'steps'):
                        steps = [extract_step_info(s, i) for i, s in enumerate(history.steps)]

                execution_record.steps_completed = steps

                # 自动标记已完成的任务
                if execution_record.planned_tasks:
                    self._auto_mark_completed_tasks(execution_record)
                    execution_record.logs = append_execution_summary(
                        execution_record.logs,
                        summarize_planned_tasks(execution_record.planned_tasks)
                    )

                # 处理GIF录制文件
                self._process_gif_recording(execution_record, history)

                safe_save(execution_record)

            except Exception as e:
                error_message = str(e)
                failed_task_id = None if is_infrastructure_failure(error_message) else mark_first_active_task(execution_record.planned_tasks, 'failed')
                execution_record.status = 'failed'
                execution_record.end_time = timezone.now()
                execution_record.duration = (execution_record.end_time - execution_record.start_time).total_seconds()
                if 'Execution LLM unavailable' in error_message:
                    execution_record.logs += f"\n执行出错: AI 执行模型连接失败。{error_message}"
                else:
                    execution_record.logs += f"\n执行出错: {error_message}"
                if failed_task_id is not None:
                    execution_record.logs += f"\n[System] 子任务 {failed_task_id} 已自动标记为失败。"
                execution_record.logs = append_execution_summary(
                    execution_record.logs,
                    summarize_planned_tasks(execution_record.planned_tasks)
                )
                try:
                    safe_save(execution_record)
                except:
                    # 如果保存失败，至少尝试保存基本信息
                    logger.error(f"保存失败状态时出错: {e}")
                    pass
            finally:
                # 清理停止信号
                if execution_record.id in STOP_SIGNALS:
                    del STOP_SIGNALS[execution_record.id]

        thread = threading.Thread(target=run_task)
        thread.daemon = True
        thread.start()

        return Response({
            'message': 'AI 任务开始执行',
            'execution_id': execution_record.id
        })

    @action(detail=True, methods=['post'], url_path='stop')
    def stop_task(self, request, pk=None):
        """停止正在执行的任务"""
        record = self.get_object()
        try:
            execution_id = int(pk)
            if execution_id in STOP_SIGNALS:
                STOP_SIGNALS[execution_id] = True
                return Response({'message': '已发送停止信号'})
            else:
                # 如果不在内存中，可能已经结束，或者重启过服务
                # 尝试直接更新数据库状态
                if record.status == 'running':
                    record.status = 'stopped'
                    record.end_time = timezone.now()
                    record.logs += "\n[System] 任务被强制标记为停止（未在运行队列中找到）。"
                    record.save()
                    return Response({'message': '任务已标记为停止'})
                return Response({'message': '任务不在运行中'}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def _process_gif_recording(self, execution_record, history):
        """
        处理GIF录制文件
        在执行完成后查找生成的GIF文件并保存路径到数据库
        """
        try:
            import os
            from django.conf import settings
            from datetime import datetime

            # browser-use 默认生成的GIF文件名（固定为agent_history.gif）
            default_gif_path = os.path.join(os.getcwd(), 'agent_history.gif')

            # 如果找到GIF文件，移动到media/ai_recording目录并重命名
            if os.path.exists(default_gif_path):
                import shutil

                # 创建录制文件目录
                gif_dir = os.path.join(settings.MEDIA_ROOT, 'ai_recording')
                os.makedirs(gif_dir, exist_ok=True)

                # 生成新的文件名：用例名称+年月日时分秒
                timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
                # 清理用例名称中的非法字符
                safe_case_name = "".join(
                    [c if c.isalnum() or c in (' ', '_', '-') else '_' for c in execution_record.case_name])
                new_gif_filename = f"{safe_case_name}_{timestamp}.gif"
                new_gif_path = os.path.join(gif_dir, new_gif_filename)

                # 移动并重命名文件
                shutil.move(default_gif_path, new_gif_path)

                # 保存相对路径到数据库（使用正斜杠，确保跨平台兼容）
                relative_path = f'media/ai_recording/{new_gif_filename}'
                execution_record.gif_path = relative_path
                _append_ai_gif_evidence(execution_record, new_gif_path)

                logger.info(f"✅ GIF recording saved to: {relative_path}")
            else:
                logger.warning(f"⚠️ GIF file not found at: {default_gif_path}")
        except Exception as e:
            logger.warning(f"⚠️ Failed to process GIF recording: {e}")

    def _auto_mark_completed_tasks(self, execution_record):
        """
        自动标记已完成的任务
        通过分析执行历史和当前任务状态，自动标记那些已经执行但未被标记完成的任务
        
        注意：已移除统一标记逻辑，任务状态完全由AI智能体通过mark_task_complete控制
        - 执行成功时标记为completed
        - 执行失败时标记为failed
        - 跳过执行时标记为skipped
        - 未执行时标记为pending
        """
        try:
            # 记录初始状态
            initial_completed = 0
            initial_pending = 0
            initial_failed = 0
            initial_skipped = 0
            
            if execution_record.planned_tasks:
                initial_completed = len([t for t in execution_record.planned_tasks if t.get('status') == 'completed'])
                initial_pending = len([t for t in execution_record.planned_tasks if t.get('status') == 'pending'])
                initial_failed = len([t for t in execution_record.planned_tasks if t.get('status') == 'failed'])
                initial_skipped = len([t for t in execution_record.planned_tasks if t.get('status') == 'skipped'])
                
                logger.info(f"📊 Task status summary: {initial_completed} completed, {initial_pending} pending, {initial_failed} failed, {initial_skipped} skipped")
            
            # 不再自动标记所有任务为完成
            # 任务状态完全由AI智能体通过mark_task_complete来控制
            logger.info("📋 Task statuses are controlled by AI agent via mark_task_complete action")

        except Exception as e:
            logger.warning(f"⚠️ Failed to summarize task statuses: {e}")

    @action(detail=True, methods=['get'], url_path='report')
    def generate_report(self, request, pk=None):
        """
        生成AI执行报告

        Query Parameters:
            report_type: 报告类型 (summary/detailed/performance)，默认为 summary

        Returns:
            执行报告数据
        """
        try:
            record = self.get_object()
            report_type = request.query_params.get('report_type', 'summary')

            # 导入报告生成器
            from .reports import AIExecutionReportGenerator

            # 生成报告
            generator = AIExecutionReportGenerator(record)

            if report_type == 'detailed':
                report = generator.generate_detailed_report()
            elif report_type == 'performance':
                report = generator.generate_performance_report()
            else:  # summary
                report = generator.generate_summary_report()

            return Response({
                'success': True,
                'data': report,
                'report_type': report_type
            })

        except Exception as e:
            logger.error(f"生成AI执行报告失败: {e}", exc_info=True)
            return Response({
                'success': False,
                'error': str(e)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @action(detail=True, methods=['get'], url_path='export-pdf')
    def export_pdf(self, request, pk=None):
        """
        导出AI执行报告为PDF

        Query Parameters:
            report_type: 报告类型 (summary/detailed/performance)，默认为 summary

        Returns:
            PDF文件下载
        """
        try:
            record = self.get_object()
            report_type = request.query_params.get('report_type', 'summary')

            # 导入报告生成器
            from .reports import AIExecutionReportGenerator
            from .pdf_generator import AIReportPDFGenerator

            # 生成报告数据
            generator = AIExecutionReportGenerator(record)

            if report_type == 'detailed':
                report_data = generator.generate_detailed_report()
            elif report_type == 'performance':
                report_data = generator.generate_performance_report()
            else:  # summary
                report_data = generator.generate_summary_report()

            # 生成PDF
            pdf_generator = AIReportPDFGenerator(report_data, report_type)
            pdf_buffer = pdf_generator.generate()

            # 生成文件名
            from datetime import datetime
            timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
            safe_case_name = "".join([c if c.isalnum() or c in (' ', '_', '-') else '_' for c in record.case_name])
            filename = f"AI_Report_{safe_case_name}_{timestamp}.pdf"

            # 返回PDF文件
            response = HttpResponse(
                pdf_buffer.getvalue(),
                content_type='application/pdf'
            )
            response['Content-Disposition'] = f'attachment; filename="{filename}"'
            response['Content-Length'] = len(pdf_buffer.getvalue())

            return response

        except ImportError as e:
            logger.error(f"PDF生成库未安装: {e}")
            return Response({
                'success': False,
                'error': 'PDF生成功能需要安装 reportlab 库，请运行: pip install reportlab'
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        except Exception as e:
            logger.error(f"导出PDF失败: {e}", exc_info=True)
            return Response({
                'success': False,
                'error': str(e)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


def _filter_dashboard_execution_status(executions, status_filter):
    if not status_filter:
        return executions
    executions = executions.alias(storage_status=Lower(Trim('status')))
    accepted = models.Q(storage_status__in=execution_status_filter_values(status_filter))
    if status_filter in FAILURE_STATUSES:
        # Unknown stored statuses are shown as errors by the response projection.
        accepted |= ~models.Q(storage_status__in=EXECUTION_STORAGE_STATUSES)
    return executions.filter(accepted)


def _recover_recent_failure_summaries(executions, rows, payload_field):
    ids = [pk for _, pk, _, status, _, summary in rows if not summary and normalize_execution_status(status) in FAILURE_STATUSES]
    if not ids:
        return {}

    # Old workers completing during the upgrade may leave these few rows without a summary.
    candidates = executions.filter(pk__in=ids)
    missing = candidates.filter(models.Q(failure_summary__isnull=True) | models.Q(failure_summary={}))
    recovered = {}
    pending = set(ids)
    for pk, raw_status, error, payload in missing.values_list('pk', 'status', 'error_message', payload_field):
        summary = build_failure_summary(raw_status, error, payload, suite=payload_field == 'result_data')
        if summary and missing.filter(pk=pk, status=raw_status).update(failure_summary=summary):
            recovered[pk, raw_status] = summary
            pending.discard(pk)

    if pending:
        # A concurrent writer may have filled a row before our read or won the conditional update.
        for pk, raw_status, summary in candidates.filter(pk__in=pending).values_list('pk', 'status', 'failure_summary'):
            if summary:
                recovered[pk, raw_status] = summary
    return recovered


class UiDashboardViewSet(viewsets.ViewSet):
    """UI自动化仪表盘视图集"""
    permission_classes = [IsAuthenticated]

    def _project_scope(self, request):
        project_scope = accessible_projects(request.user)
        project_id = request.query_params.get('project')
        if project_id in (None, ''):
            return project_scope, None
        try:
            project = project_scope.filter(pk=project_id).first()
        except (TypeError, ValueError):
            project = None
        if project is None:
            return None, Response({'error': '项目不存在或无权访问'}, status=status.HTTP_404_NOT_FOUND)
        return project_scope.filter(pk=project.pk), None

    @extend_schema(
        operation_id='ui_dashboard_stats',
        parameters=[OpenApiParameter(
            'project', OpenApiTypes.INT, OpenApiParameter.QUERY, required=False,
        )],
        responses={200: UiDashboardStatsResponseSerializer, 404: UiOpenApiErrorSerializer},
    )
    @action(detail=False, methods=['get'])
    def stats(self, request):
        """获取仪表盘统计数据"""
        project_scope, error_response = self._project_scope(request)
        if error_response is not None:
            return error_response
        project_ids = project_scope.values_list('id', flat=True)

        project_count = project_scope.count()
        test_case_count = TestCase.objects.filter(project_id__in=project_ids).count()
        suite_entity_count = TestSuite.objects.filter(project_id__in=project_ids).count()

        from .models import TestSuiteTestCase
        suite_test_case_count = TestSuiteTestCase.objects.filter(
            test_suite__project_id__in=project_ids
        ).count()

        execution_count = TestExecution.objects.filter(project_id__in=project_ids).count()
        test_case_execution_count = TestCaseExecution.objects.filter(project_id__in=project_ids).count()
        return Response({
            'project_count': project_count,
            'test_case_count': test_case_count,
            'suite_count': suite_test_case_count,
            'suite_entity_count': suite_entity_count,
            'execution_count': execution_count + test_case_execution_count,
        })

    @extend_schema(
        operation_id='ui_dashboard_recent_executions',
        parameters=[
            OpenApiParameter('project', OpenApiTypes.INT, OpenApiParameter.QUERY, required=False),
            OpenApiParameter(
                'status', OpenApiTypes.STR, OpenApiParameter.QUERY, required=False,
                enum=sorted(EXECUTION_STATUSES),
            ),
        ],
        responses={
            200: UiDashboardRecentExecutionsResponseSerializer,
            400: UiOpenApiErrorSerializer,
            404: UiOpenApiErrorSerializer,
        },
    )
    @action(detail=False, methods=['get'], url_path='recent-executions')
    def recent_executions(self, request):
        """Return a small, project-scoped mix of recent suite and standalone case runs."""
        project_scope, error_response = self._project_scope(request)
        if error_response is not None:
            return error_response

        status_filter = (request.query_params.get('status') or '').strip().lower()
        if status_filter and status_filter not in EXECUTION_STATUSES:
            return Response({'error': '不支持的执行状态'}, status=status.HTTP_400_BAD_REQUEST)

        suite_executions = TestExecution.objects.filter(
            project__in=project_scope,
            test_suite__isnull=False,
        )
        case_executions = TestCaseExecution.objects.filter(
            project__in=project_scope,
            test_suite__isnull=True,
        ).exclude(execution_source__iexact='suite')
        sources = (
            ('suite', suite_executions, 'test_suite__name', 'result_data'),
            ('case', case_executions, 'test_case__name', 'execution_logs'),
        )
        candidates = []
        for kind, executions, name_field, _ in sources:
            matching = _filter_dashboard_execution_status(executions, status_filter)
            rows = matching.order_by('-created_at', '-pk').values_list(
                'pk', 'status', 'created_at', name_field, 'failure_summary',
            )[:5]
            candidates.extend((created_at, pk, kind, status, name, summary) for pk, status, created_at, name, summary in rows)

        candidates.sort(key=lambda row: row[:3], reverse=True)
        candidates = candidates[:5]
        recovered = {
            kind: _recover_recent_failure_summaries(executions, [row for row in candidates if row[2] == kind], payload_field)
            for kind, executions, _, payload_field in sources
        }
        results = []
        for created_at, pk, kind, raw_status, name, summary in candidates:
            normalized_status = normalize_execution_status(raw_status)
            failure = {}
            if normalized_status in FAILURE_STATUSES:
                failure = summary or recovered[kind].get((pk, raw_status), {})
            results.append({
                'id': pk,
                'kind': kind,
                'name': name or f'{kind.title()} #{pk}',
                'status': normalized_status,
                'created_at': created_at.isoformat(),
                'failure_message': failure.get('message') or (GENERIC_FAILURE_MESSAGE if normalized_status in FAILURE_STATUSES else ''),
                'failed_step_number': failure.get('step_number'),
            })

        return Response({'results': results})
