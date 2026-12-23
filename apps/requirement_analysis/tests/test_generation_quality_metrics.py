import pytest
from rest_framework.test import APIClient

from apps.projects.models import Project, ProjectMember
from apps.requirement_analysis.models import TestCaseGenerationTask as GenerationTask
from apps.users.models import User


pytestmark = pytest.mark.django_db


VALID_CASE = """## AI-001: Login succeeds
### Preconditions
A registered user exists.
### Steps
1. Enter valid credentials.
2. Submit the login form.
### Expected result
The user is redirected to the dashboard.
"""


DUPLICATE_CASE = """## AI-002: Login succeeds
### Preconditions
A registered user exists.
### Steps
1. Enter valid credentials.
2. Submit the login form.
### Expected result
The user is redirected to the dashboard.
"""


def make_user(username):
    return User.objects.create_user(username=username, password='StrongPass123')


def make_task(project, user, task_id, output, *, status='completed', adopted=None):
    return GenerationTask.objects.create(
        task_id=task_id,
        title=task_id,
        requirement_text='Login requirement',
        status=status,
        final_test_cases=output,
        adopted_case_ids=adopted or [],
        project=project,
        created_by=user,
    )


def test_quality_counts_known_generation_duplicate_and_adoption_facts_and_labels_unmapped_metrics_unknown():
    owner = make_user('quality-owner')
    project = Project.objects.create(name='Quality project', owner=owner)
    make_task(project, owner, 'QUALITY-1', VALID_CASE, adopted=['AI-001'])
    make_task(project, owner, 'QUALITY-2', DUPLICATE_CASE, adopted=['AI-002'])
    make_task(project, owner, 'QUALITY-3', 'historical output without canonical cases')
    make_task(project, owner, 'QUALITY-4', '', status='generating')
    other_project = Project.objects.create(name='Other quality project', owner=owner)
    make_task(other_project, owner, 'QUALITY-5', VALID_CASE, adopted=['AI-001'])
    client = APIClient()
    client.force_authenticate(user=owner)

    response = client.get('/api/requirement-analysis/quality/', {'project_id': project.pk})

    assert response.status_code == 200
    payload = response.json()
    assert payload['task_counts'] == {
        'total': 4, 'completed': 3, 'running': 1, 'failed': 0, 'cancelled': 0,
    }
    assert payload['metrics']['generated_cases']['value'] == 2
    assert payload['metrics']['generated_cases']['coverage'] == 'partial'
    assert payload['metrics']['exact_duplicate_occurrences']['value'] == 1
    assert payload['metrics']['adopted_cases']['value'] == 2
    for key in ('modified_after_adoption', 'risk_delta', 'executed_cases', 'defects_found', 'long_term_retention'):
        assert payload['metrics'][key]['known'] is False
        assert payload['metrics'][key]['value'] is None
        assert payload['metrics'][key]['reason']


def test_quality_is_project_scoped_and_viewer_can_read_but_outsider_cannot():
    owner = make_user('quality-scope-owner')
    viewer = make_user('quality-scope-viewer')
    outsider = make_user('quality-scope-outsider')
    project = Project.objects.create(name='Quality scope project', owner=owner)
    ProjectMember.objects.create(project=project, user=viewer, role='viewer')
    make_task(project, owner, 'QUALITY-SCOPE-1', VALID_CASE)
    other_project = Project.objects.create(name='Other quality project', owner=outsider)
    make_task(other_project, outsider, 'QUALITY-SCOPE-2', VALID_CASE)
    viewer_client = APIClient()
    viewer_client.force_authenticate(user=viewer)
    outsider_client = APIClient()
    outsider_client.force_authenticate(user=outsider)

    visible = viewer_client.get('/api/requirement-analysis/quality/', {'project_id': project.pk})
    hidden = outsider_client.get('/api/requirement-analysis/quality/', {'project_id': project.pk})

    assert visible.status_code == 200
    assert visible.json()['task_counts']['total'] == 1
    assert hidden.status_code == 404
