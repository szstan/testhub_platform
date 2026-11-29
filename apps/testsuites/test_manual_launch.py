import pytest
from rest_framework.test import APIClient

from apps.projects.models import Project, ProjectMember
from apps.testcases.models import TestCase
from apps.testsuites.models import TestSuite, TestSuiteCase
from apps.users.models import User


@pytest.fixture(autouse=True)
def manual_urlconf(settings):
    settings.ROOT_URLCONF = 'apps.testcases.manual_launch_urls'


pytestmark = pytest.mark.django_db


def test_suite_rows_expose_write_scope_for_read_only_members():
    owner = User.objects.create_user(username='suite-scope-owner')
    viewer = User.objects.create_user(username='suite-scope-viewer')
    project = Project.objects.create(name='Suite scope project', owner=owner)
    ProjectMember.objects.create(project=project, user=viewer, role='viewer')
    testcase = TestCase.objects.create(
        project=project, author=owner, title='Suite case', expected_result='Expected',
    )
    suite = TestSuite.objects.create(project=project, author=owner, name='Read-only suite')
    TestSuiteCase.objects.create(testsuite=suite, testcase=testcase, order=0)
    client = APIClient()
    client.force_authenticate(viewer)

    response = client.get('/api/testsuites/')

    assert response.status_code == 200
    assert response.data['results'][0]['project']['can_write'] is False
    assert client.patch(f'/api/testsuites/{suite.pk}/', {'name': 'Forbidden'}, format='json').status_code == 403
