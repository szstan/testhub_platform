from datetime import timedelta

import pytest
from django.test import override_settings
from django.utils import timezone

from apps.executions.result_import import import_results
from apps.quality_intelligence.models import QualityRun, QualityFailure, QualityEvidence
from apps.quality_intelligence.tests.test_ci_import import ci_project
from apps.quality_intelligence.tests.test_maintenance_queue import _client, _profile, _run
from apps.projects.models import Project
from apps.users.models import User


@pytest.mark.django_db(transaction=True)
@override_settings(QUALITY_INTELLIGENCE_ENABLED=True)
def test_ci_repeated_keys_do_not_move_failures_to_passing_instances(ci_project):
    owner, _, _, project = ci_project
    xml = b'<testsuite><testcase name="same"><failure>problem</failure></testcase><testcase name="same"/></testsuite>'
    job = import_results(project=project, requested_by=owner, payload=xml, result_format='junit', external_run_id='twice').job
    run = QualityRun.objects.get(source_type='CI', source_execution_id=str(job.pk))
    assert list(run.items.order_by('attempt').values_list('attempt', flat=True)) == [1, 2]
    failure = QualityFailure.objects.get(run=run)
    assert failure.item.attempt == 1 and failure.item.outcome == 'FAIL'
    assert set(QualityEvidence.objects.filter(run=run).values_list('item__attempt', flat=True)) == {1, 2}


@pytest.mark.django_db
@override_settings(QUALITY_INTELLIGENCE_ENABLED=True)
def test_retry_and_streak_only_count_the_selected_window():
    owner = User.objects.create_user(username='maintenance-window-owner')
    project = Project.objects.create(name='Window', owner=owner)
    profile = _profile(project, 'expired.case', last_seen=timezone.now() - timedelta(days=10), fail_count=3)
    for age in (10, 12, 15):
        _run(project, profile.test_key, days_ago=age, outcomes=['FAIL'])
    url = '/api/quality-intelligence/maintenance/'
    narrow = _client(owner).get(url, {'days': 7}).data['results'][0]
    assert narrow['consecutive_failure_runs'] == narrow['retry_failed_runs'] == 0
    assert not narrow['pending_review'] and narrow['last_failure_at'] is None
    wide = _client(owner).get(url, {'days': 30}).data['results'][0]
    assert wide['consecutive_failure_runs'] == wide['retry_failed_runs'] == 3
    assert wide['pending_review'] and wide['last_failure_at']
