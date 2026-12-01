import pytest
from rest_framework.test import APIClient

from apps.projects.models import Project, ProjectMember
from apps.requirement_analysis.models import TestCaseGenerationTask as GenerationTask
from apps.users.models import User


pytestmark = pytest.mark.django_db


def make_task(task_id, creator, project, status):
    return GenerationTask(
        task_id=task_id,
        title=f'Generated task {task_id}',
        requirement_text='Synthetic requirement for an offline aggregate test.',
        status=status,
        project=project,
        created_by=creator,
    )


def test_task_statistics_aggregate_all_visible_records_and_reuse_status_filter():
    owner = User.objects.create_user(username='ai-stats-owner', password='StrongPass123')
    viewer = User.objects.create_user(username='ai-stats-viewer', password='StrongPass123')
    unrelated = User.objects.create_user(username='ai-stats-unrelated', password='StrongPass123')
    project = Project.objects.create(name='AI statistics shared project', owner=owner)
    ProjectMember.objects.create(project=project, user=viewer, role='viewer')
    unrelated_project = Project.objects.create(name='AI statistics private project', owner=unrelated)

    tasks = [
        make_task(f'AI-STATS-C-{index}', owner, project, 'completed')
        for index in range(105)
    ]
    tasks.extend([
        make_task(f'AI-STATS-{task_status.upper()}', owner, project, task_status)
        for task_status in ('pending', 'generating', 'reviewing', 'revising', 'failed', 'cancelled')
    ])
    tasks.append(make_task('AI-STATS-PRIVATE', unrelated, unrelated_project, 'completed'))
    GenerationTask.objects.bulk_create(tasks)

    client = APIClient()
    client.force_authenticate(user=viewer)
    response = client.get('/api/requirement-analysis/testcase-generation/statistics/')

    assert response.status_code == 200
    assert response.json() == {
        'total': 111,
        'completed': 105,
        'running': 4,
        'failed': 1,
        'pending': 1,
        'generating': 1,
        'reviewing': 1,
        'revising': 1,
        'cancelled': 1,
    }

    revising = client.get(
        '/api/requirement-analysis/testcase-generation/statistics/',
        {'status': 'revising'},
    )
    assert revising.status_code == 200
    assert revising.json()['total'] == 1
    assert revising.json()['running'] == 1
    assert revising.json()['revising'] == 1

    listed = client.get('/api/requirement-analysis/testcase-generation/', {'status': 'revising'})
    assert listed.status_code == 200
    assert listed.json()['count'] == revising.json()['total']
    assert [task['status'] for task in listed.json()['results']] == ['revising']
