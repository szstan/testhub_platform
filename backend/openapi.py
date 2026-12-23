"""Preserve published SDK type names for fields sharing an enum value set."""
from copy import deepcopy


# drf-spectacular names an enum by its values, not its use site. These fields
# had distinct names before the value sets were pinned in ENUM_NAME_OVERRIDES.
_ENUM_ALIASES = (
    ('UiTestCaseStep', 'action_type', 'UiTestCaseStepActionTypeEnum', 'TestCaseStepActionTypeEnum'),
    ('PatchedUiTestCaseStep', 'action_type', 'UiTestCaseStepActionTypeEnum', 'TestCaseStepActionTypeEnum'),
    ('TestSuiteWithScripts', 'execution_status', 'ExecutionStatusA61Enum', 'TestSuiteWithScriptsExecutionStatusEnum'),
    ('ExecutionJob', 'final_status', 'StatusAfaEnum', 'FinalStatusEnum'),
    ('TestCaseGenerationTask', 'output_mode', 'DefaultOutputModeEnum', 'OutputModeEnum'),
    ('PatchedTestCaseGenerationTask', 'output_mode', 'DefaultOutputModeEnum', 'OutputModeEnum'),
    ('AppiumRecordedStep', 'type', 'ActionDe0Enum', 'TypeDe0Enum'),
    ('PerfRegressionWindowAnalysisResponse', 'unavailable_metrics', 'MetricEnum', 'UnavailableMetricsEnum'),
)


# Public SDK names from the published contract. Changing a serializer from
# object to list must not silently rename a client method. In particular, the
# historic *_retrieve names below belong to collection GETs, not detail GETs.
_OPERATION_IDS = {
    ('get', '/api/api-testing/dashboard/stats/'): 'api_api_testing_dashboard_stats_retrieve',
    ('post', '/api/api-testing/test-suites/{id}/add-requests/'): 'api_api_testing_test_suites_add_requests_create',
    ('get', '/api/app-automation/config/current/'): 'api_app_automation_config_current_retrieve',
    ('post', '/api/app-automation/config/save/'): 'api_app_automation_config_save_create',
    ('get', '/api/app-automation/dashboard/statistics/'): 'api_app_automation_dashboard_statistics_retrieve',
    ('get', '/api/monitor/dashboard/'): 'api_monitor_dashboard_retrieve',
    ('get', '/api/perf-testing/comparison-reports/{id}/'): 'perf_comparison_reports_retrieve',
    ('delete', '/api/perf-testing/comparison-reports/{id}/'): 'perf_comparison_reports_destroy',
    ('get', '/api/projects/{project_id}/members/'): 'api_projects_members_retrieve',
    ('get', '/api/projects/all/'): 'api_projects_all_retrieve',
    ('get', '/api/testsuites/{id}/test_cases/'): 'api_testsuites_test_cases_retrieve',
    ('get', '/api/testsuites/{id}/testcases/'): 'api_testsuites_testcases_retrieve',
    ('get', '/api/ui-automation/config/environment/check_environment/'): 'api_ui_automation_config_environment_check_environment_retrieve',
    ('post', '/api/ui-automation/config/environment/install_driver/'): 'api_ui_automation_config_environment_install_driver_create',
    ('get', '/api/ui-automation/dashboard/stats/'): 'api_ui_automation_dashboard_stats_retrieve',
    ('get', '/api/versions/projects/{project_id}/versions/'): 'api_versions_projects_versions_retrieve',
}
for _resource in ('artifacts', 'attempts', 'step-results'):
    _collection = f'/api/executions/{_resource}/'
    _name = f"api_executions_{_resource.replace('-', '_')}_retrieve"
    _OPERATION_IDS['get', _collection] = _name
    _OPERATION_IDS['get', _collection + '{id}/'] = _name + '_2'


def preserve_operation_ids(result, **kwargs):
    paths = result.get('paths', {})
    for (method, path), name in _OPERATION_IDS.items():
        operation = paths.get(path, {}).get(method)
        if operation is not None:
            operation['operationId'] = name
    return result


def preserve_enum_aliases(result, **kwargs):
    schemas = result.get('components', {}).get('schemas', {})
    for model, field, canonical, alias in _ENUM_ALIASES:
        prop = schemas.get(model, {}).get('properties', {}).get(field, {})
        node = prop.get('items', prop)
        for item in node.get('allOf', [node]):
            # Never force an old choice set onto a field that has changed.
            if item.get('$ref') != f'#/components/schemas/{canonical}' or canonical not in schemas:
                continue
            if alias in schemas and schemas[alias] != schemas[canonical]:
                raise ValueError(f'OpenAPI enum alias conflicts with existing component: {alias}')
            schemas[alias] = deepcopy(schemas[canonical])
            item['$ref'] = f'#/components/schemas/{alias}'
    return result
