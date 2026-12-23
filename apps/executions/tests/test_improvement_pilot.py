"""Exercise the documented pilot against disposable Django tables only."""
from pathlib import Path

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APIClient

from apps.executions.models import ExecutionJob
from apps.projects.models import Project
from apps.quality_intelligence.models import QualityRun
from apps.testcases.models import TestCase as Case
from apps.users.models import User
from scripts.ci_quality_loop import analyze_junit, stable_external_run_id


@pytest.mark.django_db(transaction=True)
@override_settings(QUALITY_INTELLIGENCE_ENABLED=True)
def test_documented_pilot_replays_and_recovers_without_overwriting_first_failure():
    owner = User.objects.create_user(username='pilot-evidence-owner')
    project = Project.objects.create(name='Synthetic pilot', owner=owner)
    for ref in ('pilot.login', 'pilot.refund'):
        Case.objects.create(author=owner, project=project, title=ref, external_ref=ref)
    client = APIClient()
    client.force_authenticate(owner)
    base = '/api/executions/'

    def upload(attempt, outcome):
        path = Path(__file__).resolve().parents[3] / 'docs' / 'examples' / f'testhub-pilot-{outcome}.xml'
        assert analyze_junit(path)['tests'] == 2
        return client.post(base + 'import-results/', {
            'project_id': project.pk, 'format': 'junit', 'build_reference': 'pilot-build',
            'external_run_id': stable_external_run_id('demo/shop', '42', str(attempt), 'backend', '0'),
            'file': SimpleUploadedFile('report.xml', path.read_bytes(), content_type='application/xml'),
        }, format='multipart')

    first = upload(1, 'failed')
    assert first.status_code == 201 and first.data['matched'] == 2 and first.data['failed'] == 1
    old = first.data['job_id']
    assert upload(1, 'failed').data['job_id'] == old
    assert upload(1, 'recovered').status_code == 400
    build = ExecutionJob.objects.get(pk=old).build_id
    decision = base + f'builds/{build}/decision/'
    assert client.get(decision).data['verdict'] == 'blocked'
    assert client.post(base + f'jobs/{old}/release-gate/', {}, format='json').status_code == 409
    second = upload(2, 'recovered')
    assert second.status_code == 201 and second.data['unmatched'] == 0
    new = second.data['job_id']
    assert new != old
    assert QualityRun.objects.filter(source_type='CI', project_id=str(project.pk)).count() == 2
    assert client.get(decision).data['verdict'] == 'incomplete'
    args = {'baseline_job_id': old, 'max_unmatched': 0, 'max_failed': 0}
    result = client.post(base + f'jobs/{new}/release-gate/', args, format='json')
    assert result.status_code == 200 and result.data['passed'], result.data
    assert result.data['diff']['fixed_failures'] == ['pilot.refund']
    review = client.get(decision).data
    assert review['verdict'] == 'review' and review['recovered'] == 1
    assert review['series'] == 1 and review['jobs'] == 2
    assert ExecutionJob.objects.get(pk=old).final_status == 'failed'
