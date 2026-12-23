from types import SimpleNamespace
from typing import Any, get_type_hints

from rest_framework import serializers

from apps.core.serializers import UnifiedNotificationConfigSerializer
from apps.data_factory.serializers import DataFactoryRecordSerializer
from apps.executions.serializers import (
    ExecutionDatasetSerializer,
    ExecutionJobSerializer,
    ExecutionProfileSerializer,
    ExecutionSourceBindingSerializer,
    ExecutionSourceReferenceSerializer,
    TestPlanCaseSummarySerializer as PlanCaseSummarySchema,
    TestPlanDetailSerializer as PlanDetailSerializer,
    TestPlanSerializer as PlanSerializer,
    TestRunProgressSerializer as RunProgressSchema,
    TestRunSerializer as RunSerializer,
)
from apps.llm_judge.serializers import JudgeBatchSerializer
from apps.mcp.serializers import McpPendingConfirmSerializer
from apps.monitor.serializers import AlertEventSerializer, MonitorCheckLogSerializer
from apps.perf_testing.serializers import (
    PerfBaselineSerializer,
    PerfDataFileSerializer,
    PerfExecutionDetailSerializer,
    PerfExecutionListSerializer,
    PerfJsonValueField,
    PerfProjectSerializer,
    PerfScenarioLastExecutionSerializer,
    PerfScenarioListSerializer,
    PerfScenarioSerializer,
)
from apps.requirement_analysis.serializers import (
    AIModelConfigSerializer,
    AnalysisTaskSerializer,
    RequirementDocumentSerializer,
    TestCaseGenerationTaskSerializer as GenerationTaskSerializer,
)
from apps.reviews.serializers import SimpleProjectSerializer
from apps.testcases.serializers import (
    TestCaseImportRecordDetailSerializer as ImportRecordDetailSerializer,
    TestCaseListSerializer as CaseListSerializer,
    TestCaseListUserSummarySerializer as CaseUserSummarySerializer,
    TestCaseSyncProfileSerializer as SyncProfileSerializer,
)


def test_warned_method_return_annotations_match_wire_types():
    expected = (
        (ExecutionSourceBindingSerializer.get_can_write, bool),
        (ExecutionSourceBindingSerializer.get_source_reference, dict[str, str | int] | None),
        (ExecutionSourceBindingSerializer.get_route_configured, bool),
        (ExecutionSourceBindingSerializer.get_executor_status, str),
        (ExecutionDatasetSerializer.get_variants_count, int),
        (ExecutionDatasetSerializer.get_is_expired, bool),
        (ExecutionProfileSerializer.get_secret_configured, bool),
        (ExecutionJobSerializer.get_executor_status, str),
        (ExecutionJobSerializer.get_source_binding_status, str),
        (ExecutionJobSerializer.get_execution_supported, bool),
        (ExecutionJobSerializer.get_attempts_count, int),
        (ExecutionJobSerializer.get_can_write, bool),
        (RunSerializer.get_can_write, bool),
        (RunSerializer.get_progress, dict[str, int | float]),
        (PlanSerializer.get_project_ids, list[int]),
        (PlanSerializer.get_version_id, int | None),
        (PlanDetailSerializer.get_project_ids, list[int]),
        (PlanDetailSerializer.get_version_id, int | None),
        (PlanDetailSerializer.get_testcases, list[dict[str, int | str]]),
        (PerfProjectSerializer.get_scenario_count, int),
        (PerfProjectSerializer.get_execution_count, int),
        (PerfScenarioListSerializer.get_load_model, str),
        (PerfScenarioSerializer.get_has_active_execution, bool),
        (PerfExecutionListSerializer.get_executed_by_name, str),
        (PerfExecutionDetailSerializer.get_has_raw_detail, bool),
        (PerfBaselineSerializer.get_set_by_name, str),
        (PerfDataFileSerializer.get_uploaded_by_name, str),
        (PerfDataFileSerializer.get_file_size, int),
        (RequirementDocumentSerializer.get_file_url, str | None),
        (AnalysisTaskSerializer.get_duration, float | None),
        (AIModelConfigSerializer.get_api_key_masked, str),
        (GenerationTaskSerializer.get_canonical_cases, list[dict[str, Any]]),
        (CaseListSerializer.get_author, dict[str, int | str] | None),
        (CaseListSerializer.get_assignee, dict[str, int | str] | None),
        (ImportRecordDetailSerializer.get_failure_report_url, str | None),
        (SyncProfileSerializer.get_secret_configured, bool),
        (SimpleProjectSerializer.get_can_write, bool),
        (DataFactoryRecordSerializer.get_tool_name_display, str),
        (McpPendingConfirmSerializer.get_can_approve, bool),
        (MonitorCheckLogSerializer.get_target_name, str),
        (MonitorCheckLogSerializer.get_type, str),
        (AlertEventSerializer.get_target_name, str),
        (AlertEventSerializer.get_acknowledged_by_username, str),
    )

    for method, expected_type in expected:
        assert get_type_hints(method).get('return') == expected_type


def test_composite_json_method_fields_keep_their_actual_wire_shapes():
    class Relation:
        def __init__(self, values):
            self.values = values

        def all(self):
            return self.values

        def prefetch_related(self, *_args):
            return self

    testcase = SimpleNamespace(
        id=17,
        title='Example',
        priority='high',
        test_type='functional',
        project=SimpleNamespace(name='Project'),
    )
    plan = SimpleNamespace(
        test_runs=Relation([SimpleNamespace(testcases=Relation([testcase]))]),
    )
    assert PlanDetailSerializer().get_testcases(plan) == [{
        'id': 17,
        'title': 'Example',
        'priority': 'high',
        'test_type': 'functional',
        'project__name': 'Project',
    }]

    binding = ExecutionSourceBindingSerializer()
    assert binding.get_source_reference(SimpleNamespace(
        source_type='api', source_id='api:request:17',
    )) == {
        'source_type': 'api', 'kind': 'request', 'object_id': 17,
        'canonical': 'api:request:17',
    }
    assert binding.get_source_reference(SimpleNamespace(
        source_type='api', source_id='invalid',
    )) is None

    last_execution = PerfScenarioListSerializer().get_last_execution(SimpleNamespace(
        _latest_exec_id=5,
        _latest_exec_no='PERF-5',
        _latest_exec_status='COMPLETED',
        _latest_exec_sla='PASSED',
        _latest_exec_created=None,
        _latest_summary={'tps': 'Infinity', 'p95_rt': None, 'error_rate': 0},
    ))
    assert last_execution == {
        'id': 5,
        'execution_no': 'PERF-5',
        'status': 'COMPLETED',
        'sla_result': 'PASSED',
        'tps': 'Infinity',
        'p95_rt': None,
        'error_rate': 0,
        'created_at': None,
    }
    assert PerfScenarioListSerializer().get_last_execution(SimpleNamespace(
        _latest_exec_id=None,
        executions=SimpleNamespace(order_by=lambda *_args: SimpleNamespace(first=lambda: None)),
    )) is None


def test_nullable_nested_fields_and_unconstrained_json_values_are_preserved():
    user_summary = CaseUserSummarySerializer(allow_null=True)
    assert user_summary.allow_null is True
    assert isinstance(user_summary.fields['id'], serializers.IntegerField)
    assert isinstance(user_summary.fields['username'], serializers.CharField)

    source_reference = ExecutionSourceReferenceSerializer(allow_null=True)
    assert source_reference.allow_null is True
    assert tuple(source_reference.fields) == ('source_type', 'kind', 'object_id', 'canonical')
    assert isinstance(source_reference.fields['object_id'], serializers.IntegerField)

    progress = RunProgressSchema()
    assert progress.fields['tested'].required is False
    assert isinstance(progress.fields['progress'], serializers.FloatField)

    case_summary = PlanCaseSummarySchema(many=True)
    assert isinstance(case_summary.child.fields['id'], serializers.IntegerField)
    assert isinstance(case_summary.child.fields['project__name'], serializers.CharField)

    last_execution = PerfScenarioLastExecutionSerializer()
    assert last_execution.fields['created_at'].allow_null is True
    for name in ('tps', 'p95_rt', 'error_rate'):
        field = last_execution.fields[name]
        assert isinstance(field, PerfJsonValueField)
        assert field.allow_null is True

    config = SimpleNamespace(webhook_bots={
        'feishu': {'name': 'QA', 'enabled': False, 'webhook_url': 'https://example.test/hook'},
    })
    display = UnifiedNotificationConfigSerializer().get_webhook_bots_display(config)
    assert display == [{
        'type': 'feishu',
        'name': 'QA',
        'enabled': False,
        'enable_ui_automation': True,
        'enable_api_testing': True,
        'webhook_url_configured': True,
    }]

    batch = SimpleNamespace(
        case_results=SimpleNamespace(all=lambda: []),
        results_buffer={'legacy_payload': True},
    )
    assert JudgeBatchSerializer().get_results_buffer(batch) == {'legacy_payload': True}

    assert RequirementDocumentSerializer().get_file_url(SimpleNamespace(file=None)) is None
    assert AnalysisTaskSerializer().get_duration(SimpleNamespace(
        started_at=None, completed_at=None,
    )) is None
    assert PerfScenarioListSerializer().get_last_execution(SimpleNamespace(
        _latest_exec_id=None,
        executions=SimpleNamespace(order_by=lambda *_args: SimpleNamespace(first=lambda: None)),
    )) is None
    assert CaseListSerializer().get_author(SimpleNamespace(author=None)) is None
    assert CaseListSerializer().get_assignee(SimpleNamespace(assignee=None)) is None
    assert MonitorCheckLogSerializer().get_target_name(SimpleNamespace(target=None)) == ''
    assert MonitorCheckLogSerializer().get_type(SimpleNamespace(target=None)) == ''
    assert AlertEventSerializer().get_acknowledged_by_username(
        SimpleNamespace(acknowledged_by=None),
    ) == ''
