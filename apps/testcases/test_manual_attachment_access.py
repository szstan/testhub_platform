import pytest
from rest_framework.test import APIClient

from apps.projects.models import Project
from apps.testcases.models import TestCase, TestCaseAttachment
from apps.users.models import User

pytestmark = pytest.mark.django_db


def test_missing_attachment_is_a_scoped_404_without_file_path_leak(settings, tmp_path):
    settings.ROOT_URLCONF = 'apps.testcases.manual_launch_urls'
    settings.MEDIA_ROOT = str(tmp_path)
    owner = User.objects.create_user(username='missing-attachment-owner')
    other = User.objects.create_user(username='attachment-outsider')
    project = Project.objects.create(name='Attachment project', owner=owner)
    case = TestCase.objects.create(project=project, author=owner, title='Attachment case')
    attachment = TestCaseAttachment.objects.create(
        testcase=case, uploaded_by=owner, name='evidence.txt', file='testcase_attachments/missing.txt',
    )
    client = APIClient()
    client.force_authenticate(owner)
    response = client.get(f'/api/testcases/{case.pk}/attachments/{attachment.pk}/download/')
    assert response.status_code == 404, response.data
    assert str(tmp_path) not in str(response.data)
    assert '重新上传' in str(response.data)
    client.force_authenticate(other)
    denied = client.get(f'/api/testcases/{case.pk}/attachments/{attachment.pk}/download/')
    assert denied.status_code == 404
    assert '重新上传' not in str(denied.data)
