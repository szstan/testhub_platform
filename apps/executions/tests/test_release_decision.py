from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.defects.models import Defect
from apps.executions.models import ExecutionBuild, ExecutionArtifact, ExecutionQualityGateEvaluation
from apps.executions.result_import import import_results
from apps.executions.run_comparison import evaluate_release_gate
from apps.executions.tests.test_result_import import execution_fixture
from apps.projects.models import Project
from apps.users.models import User
from apps.versions.models import Version

pytestmark = pytest.mark.django_db


@pytest.fixture
def pilot(execution_fixture):
    owner, project, case = execution_fixture
    client = APIClient()
    client.force_authenticate(owner)

    def send(*, build='abc', attempt=1, shard=0, failure=False, gate=True, name='backend'):
        fail = '<failure>private cause</failure>' if failure else ''
        payload = f'<testsuite><testcase name="x"><properties><property name="external_ref" value="{case.external_ref}"/></properties>{fail}</testcase></testsuite>'
        job = import_results(
            project=project, payload=payload.encode(), result_format='junit', requested_by=owner,
            external_run_id=f'github:org/repo:run:11:attempt:{attempt}:suite:{name}:shard:{shard}', build_reference=build,
        ).job
        if gate:
            evaluate_release_gate(job, evaluated_by=owner)
        return job

    return client, send, owner, project


def url(build):
    return f'/api/executions/builds/{build.pk}/decision/'


def test_decision_recovers_only_within_one_series_and_one_build(pilot):
    client, send, owner, project = pilot
    failed = send(failure=True)
    assert client.get(url(failed.build)).data['verdict'] == 'blocked'
    passed = send(attempt=2)
    send(shard=1)
    send(shard=2, build='other', failure=True)
    before = ExecutionQualityGateEvaluation.objects.count()
    response = client.get(url(passed.build))
    assert response.status_code == 200
    data = response.data
    assert (data['verdict'], data['jobs'], data['series'], data['checked'], data['recovered']) == ('review', 3, 2, 2, 1), data
    row = next(row for row in data['rows'] if row['recovered'])
    assert row['job'] == passed.pk and row['first_job'] == failed.pk
    assert 'private cause' not in str(data) and 'org/repo' not in str(data)
    assert ExecutionQualityGateEvaluation.objects.count() == before
    assert client.get(url(passed.build), {'scope': 'version'}).status_code == 400
    assert client.get(url(passed.build), {'scope': 'abc'}).status_code == 400
    client.force_authenticate(User.objects.create_user(username='outside'))
    assert client.get(url(passed.build)).status_code == 404


def test_version_scope_excludes_unrelated_jobs_and_includes_open_blockers(pilot):
    client, send, owner, project = pilot
    v = Version.objects.create(name='release', created_by=owner)
    v.projects.add(project)
    job = send()
    other = send(build='def', shard=2, failure=True)
    send(build='exclude', shard=3)
    ExecutionBuild.objects.filter(pk__in=[job.build_id, other.build_id]).update(version=v)
    assert client.get(url(job.build)).data['verdict'] == 'review'
    data = client.get(url(job.build), {'scope': 'version'}).data
    assert data['verdict'] == 'blocked' and data['jobs'] == 2
    Defect.objects.create(project=project, version=v, severity='critical', title='Verify', reporter=owner, status='resolved')
    data = client.get(url(job.build)).data
    assert data['verdict'] == 'blocked' and data['open_severe_defects'] == 1
    v.projects.clear()
    assert client.get(url(job.build)).status_code == 400


def test_an_attempt_gap_never_downgrades_a_known_failure(pilot):
    client, send, owner, project = pilot
    failed = send(attempt=3, failure=True)
    response = client.get(url(failed.build)).data
    assert response['verdict'] == 'blocked' and response['rows'][0]['reason'] == 'failed'


def test_decision_never_infers_approval_from_empty_or_obsolete_proof(pilot):
    client, send, owner, project = pilot
    build = ExecutionBuild.objects.create(name='nothing', build_number='n', project=project)
    assert client.get(url(build)).data['verdict'] == 'incomplete'
    job = send(gate=False)
    assert client.get(url(job.build)).data['rows'][0]['reason'] == 'missing_gate'
    evaluate_release_gate(job, evaluated_by=owner)
    assert client.get(url(job.build)).data['verdict'] == 'review'
    ExecutionArtifact.objects.filter(attempt_id=job.final_attempt_id).update(retention_until=timezone.now() - timedelta(days=1))
    assert client.get(url(job.build)).data['rows'][0]['reason'] == 'missing_report'
    skipped = send(build='skipped', attempt=2)
    assert client.get(url(skipped.build)).data['verdict'] == 'incomplete'
    foreign = Project.objects.create(name='Foreign', owner=User.objects.create_user(username='other-owner'))
    ExecutionBuild.objects.filter(pk=build.pk).update(project=foreign)
    assert client.get(url(build)).status_code == 404
