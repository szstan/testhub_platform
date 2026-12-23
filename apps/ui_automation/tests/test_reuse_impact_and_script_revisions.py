import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.ui_automation.models import (
    Element,
    LocatorStrategy,
    PageObject,
    PageObjectElement,
    ScriptElementUsage,
    ScriptStep,
    TestCase as UiTestCase,
    TestCaseStep as UiTestCaseStep,
    TestScript as UiTestScript,
    TestScriptRevision as UiTestScriptRevision,
    TestSuite as UiTestSuite,
    TestSuiteScript as UiTestSuiteScript,
    TestSuiteTestCase as UiTestSuiteTestCase,
    UiProject,
)


@pytest.fixture
def reference_context(db):
    user_model = get_user_model()
    owner = user_model.objects.create_user(username='ui-reference-owner')
    outsider = user_model.objects.create_user(username='ui-reference-outsider')
    project = UiProject.objects.create(
        name='reference-project', base_url='https://reference.example.test', owner=owner,
    )
    other_project = UiProject.objects.create(
        name='foreign-project', base_url='https://foreign.example.test', owner=outsider,
    )
    strategy = LocatorStrategy.objects.create(name='css')
    element = Element.objects.create(
        project=project, name='submit', locator_strategy=strategy, locator_value='#submit', created_by=owner,
    )
    foreign_element = Element.objects.create(
        project=other_project, name='foreign-submit', locator_strategy=strategy,
        locator_value='#foreign-submit', created_by=outsider,
    )
    client = APIClient()
    client.force_authenticate(user=owner)
    return {
        'client': client,
        'owner': owner,
        'outsider': outsider,
        'project': project,
        'other_project': other_project,
        'element': element,
        'foreign_element': foreign_element,
    }


def test_locator_impact_uses_saved_same_project_foreign_keys(reference_context):
    context = reference_context
    project = context['project']
    element = context['element']
    script = UiTestScript.objects.create(project=project, name='checkout', content='source')
    page_object = PageObject.objects.create(project=project, name='Checkout', class_name='CheckoutPage')
    PageObjectElement.objects.create(page_object=page_object, element=element, method_name='submit_button')
    ScriptStep.objects.create(
        script=script, step_order=1, action_type='CLICK', target_element=element, description='direct element',
    )
    ScriptStep.objects.create(
        script=script, step_order=2, action_type='CLICK', page_object=page_object, description='shared page object',
    )
    ScriptElementUsage.objects.create(script=script, element=element, usage_type='CLICK', line_number=7)
    case = UiTestCase.objects.create(project=project, name='checkout case', created_by=context['owner'])
    UiTestCaseStep.objects.create(test_case=case, step_number=4, action_type='click', element=element)
    suite = UiTestSuite.objects.create(project=project, name='checkout suite')
    UiTestSuiteScript.objects.create(test_suite=suite, test_script=script)
    UiTestSuiteTestCase.objects.create(test_suite=suite, test_case=case)

    foreign_script = UiTestScript.objects.create(
        project=context['other_project'], name='foreign script', content='foreign source',
    )
    foreign_page_object = PageObject.objects.create(
        project=context['other_project'], name='Foreign', class_name='ForeignPage',
    )
    PageObjectElement.objects.create(
        page_object=foreign_page_object, element=context['foreign_element'], method_name='foreign_button',
    )
    ScriptStep.objects.create(
        script=foreign_script, step_order=1, action_type='CLICK',
        target_element=context['foreign_element'], description='foreign reference',
    )

    response = context['client'].get(f'/api/ui-automation/elements/{element.pk}/impact/')

    assert response.status_code == 200
    assert response.data['project_id'] == project.pk
    assert response.data['page_objects'] == [{
        'id': page_object.pk, 'name': 'Checkout', 'method_names': ['submit_button'],
    }]
    assert response.data['scripts'] == [{
        'id': script.pk,
        'name': 'checkout',
        'references': ['page_object_step', 'script_element_usage', 'script_step_element'],
    }]
    assert response.data['test_cases'] == [{
        'id': case.pk, 'name': 'checkout case', 'step_numbers': [4],
    }]
    assert response.data['test_suites'] == [{
        'id': suite.pk, 'name': 'checkout suite', 'references': ['suite_case', 'suite_script'],
    }]
    assert response.data['coverage']['source'] == 'declared_foreign_keys'
    assert response.data['coverage']['static_code_analysis'] is False
    assert 'inline_code_locator' in response.data['coverage']['blind_spots']
    assert foreign_script.name not in str(response.data)
    assert foreign_page_object.name not in str(response.data)


def test_page_object_cannot_link_an_element_from_another_project(reference_context):
    page_object = PageObject.objects.create(
        project=reference_context['project'], name='Checkout', class_name='CheckoutPage',
    )

    response = reference_context['client'].post('/api/ui-automation/page-object-elements/', {
        'page_object_id': page_object.pk,
        'element_id': reference_context['foreign_element'].pk,
        'method_name': 'foreign_button',
    }, format='json')

    assert response.status_code == 400
    assert 'element_id' in response.data
    assert not PageObjectElement.objects.filter(page_object=page_object).exists()


def test_script_edits_record_private_snapshots_and_confirmed_rollback_is_version_fenced(reference_context):
    client = reference_context['client']
    created = client.post('/api/ui-automation/test-scripts/', {
        'project': reference_context['project'].pk,
        'name': 'history script',
        'content': 'credential = "initial-private-value"',
    }, format='json')
    assert created.status_code == 201
    script = UiTestScript.objects.get(project=reference_context['project'], name='history script')
    initial_revision = UiTestScriptRevision.objects.get(script=script, revision=1)
    assert initial_revision.action == 'create'
    assert initial_revision.changed_by == reference_context['owner']
    assert initial_revision.before_snapshot == {}
    assert initial_revision.after_snapshot['content'] == 'credential = "initial-private-value"'

    edited = client.patch(f'/api/ui-automation/test-scripts/{script.pk}/', {
        'content': 'credential = "second-private-value"',
    }, format='json')
    assert edited.status_code == 200
    assert edited.data['revision'] == 2
    revision = UiTestScriptRevision.objects.get(script=script, revision=2)
    assert revision.changed_by == reference_context['owner']
    assert revision.before_snapshot['content'] == 'credential = "initial-private-value"'
    assert revision.after_snapshot['content'] == 'credential = "second-private-value"'

    history = client.get(f'/api/ui-automation/test-scripts/{script.pk}/revisions/')
    assert history.status_code == 200
    history_rows = history.data.get('results', history.data) if isinstance(history.data, dict) else history.data
    assert history_rows[0]['script_id'] == script.pk
    assert history_rows[0]['revision'] == 2
    assert history_rows[0]['previous_revision'] == 1
    assert history_rows[0]['changed_by_name'] == reference_context['owner'].username
    assert history_rows[0]['changed_fields'] == ['content']
    history_text = str(history.data)
    assert 'initial-private-value' not in history_text
    assert 'second-private-value' not in history_text
    assert 'before_snapshot' not in history_text
    assert 'after_snapshot' not in history_text

    for invalid in (True, 1.9, '1.0', -1, 2**64):
        response = client.post(f'/api/ui-automation/test-scripts/{script.pk}/rollback/', {
            'history_id': revision.pk,
            'target_revision': invalid,
            'expected_revision': 2,
        }, format='json')
        assert response.status_code == 400
    missing_history = client.post(f'/api/ui-automation/test-scripts/{script.pk}/rollback/', {
        'target_revision': 1,
        'expected_revision': 2,
    }, format='json')
    assert missing_history.status_code == 400
    assert UiTestScriptRevision.objects.filter(script=script).count() == 2

    rolled_back = client.post(f'/api/ui-automation/test-scripts/{script.pk}/rollback/', {
        'history_id': revision.pk,
        'target_revision': 1,
        'expected_revision': 2,
    }, format='json')
    assert rolled_back.status_code == 200
    assert rolled_back.data == {
        'id': script.pk, 'revision': 3, 'target_revision': 1, 'action': 'rollback',
    }
    script.refresh_from_db()
    assert script.content == 'credential = "initial-private-value"'
    assert script.revision == 3
    assert UiTestScriptRevision.objects.filter(script=script).count() == 3
    rollback_revision = UiTestScriptRevision.objects.get(script=script, revision=3)
    assert rollback_revision.action == 'rollback'
    assert rollback_revision.changed_by == reference_context['owner']

    stale = client.post(f'/api/ui-automation/test-scripts/{script.pk}/rollback/', {
        'history_id': rollback_revision.pk,
        'target_revision': 2,
        'expected_revision': 2,
    }, format='json')
    assert stale.status_code == 409
    assert stale.data['error'] == 'script_revision_conflict'
    assert stale.data['current_revision'] == 3
    script.refresh_from_db()
    assert script.content == 'credential = "initial-private-value"'
    assert UiTestScriptRevision.objects.filter(script=script).count() == 3


def test_script_rollback_requires_history_row_from_the_target_script(reference_context):
    client = reference_context['client']
    project_id = reference_context['project'].pk
    base = '/api/ui-automation/test-scripts/'

    def make_script(name, revision_count):
        created = client.post(base, {
            'project': project_id, 'name': name, 'content': f'{name}-1',
        }, format='json')
        assert created.status_code == 201, created.data
        script = UiTestScript.objects.get(project_id=project_id, name=name)
        for number in range(2, revision_count + 1):
            edited = client.patch(f'{base}{script.pk}/', {'content': f'{name}-{number}'}, format='json')
            assert edited.status_code == 200
        script.refresh_from_db()
        return script

    script_a = make_script('history-A', 3)
    script_b = make_script('history-B', 4)
    history_a = client.get(f'{base}{script_a.pk}/revisions/').data['results'][0]
    history_b = client.get(f'{base}{script_b.pk}/revisions/').data['results'][0]
    assert history_a['script_id'] == script_a.pk
    assert history_a['previous_revision'] == 2

    crossed = client.post(f'{base}{script_b.pk}/rollback/', {
        'history_id': history_a['id'],
        'target_revision': history_a['previous_revision'],
        'expected_revision': script_b.revision,
    }, format='json')
    mismatched_target = client.post(f'{base}{script_b.pk}/rollback/', {
        'history_id': history_b['id'],
        'target_revision': history_b['previous_revision'] - 1,
        'expected_revision': script_b.revision,
    }, format='json')

    assert crossed.status_code == 404
    assert mismatched_target.status_code == 400
    script_a.refresh_from_db()
    script_b.refresh_from_db()
    assert script_a.content == 'history-A-3'
    assert script_a.revision == 3
    assert script_b.content == 'history-B-4'
    assert script_b.revision == 4
    assert UiTestScriptRevision.objects.filter(script=script_b).count() == 4


def test_script_revision_routes_hide_foreign_project_history_and_rollback(reference_context):
    foreign_script = UiTestScript.objects.create(
        project=reference_context['other_project'], name='private script', content='private source',
    )
    foreign_script.content = 'changed private source'
    foreign_script.revision = 2
    foreign_script.save()
    foreign_revision = UiTestScriptRevision.objects.create(
        script=foreign_script,
        project=reference_context['other_project'],
        revision=2,
        before_snapshot={
            'name': 'private script', 'description': '', 'script_type': 'LOW_CODE',
            'content': 'private source', 'language': 'python', 'framework': 'playwright',
            'project_id': reference_context['other_project'].pk,
        },
        after_snapshot={
            'name': 'private script', 'description': '', 'script_type': 'LOW_CODE',
            'content': 'changed private source', 'language': 'python', 'framework': 'playwright',
            'project_id': reference_context['other_project'].pk,
        },
        changed_by=reference_context['outsider'],
    )

    history = reference_context['client'].get(
        f'/api/ui-automation/test-scripts/{foreign_script.pk}/revisions/',
    )
    rollback = reference_context['client'].post(
        f'/api/ui-automation/test-scripts/{foreign_script.pk}/rollback/',
        {
            'history_id': foreign_revision.pk,
            'target_revision': 1,
            'expected_revision': 2,
        }, format='json',
    )

    assert history.status_code == 404
    assert rollback.status_code == 404
    foreign_script.refresh_from_db()
    assert foreign_script.content == 'changed private source'
    assert foreign_script.revision == 2
