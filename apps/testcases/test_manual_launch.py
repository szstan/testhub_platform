import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.projects.models import Project, ProjectMember
from apps.testcases.models import TestCase, TestCaseAttachment, TestCaseComment, TestCaseImportRecord
from apps.users.models import User


@pytest.fixture(autouse=True)
def manual_urlconf(settings):
    settings.ROOT_URLCONF = 'apps.testcases.manual_launch_urls'


pytestmark = pytest.mark.django_db


def _case(project, author, title='Manual case'):
    return TestCase.objects.create(
        project=project, author=author, title=title, expected_result='Expected',
        preconditions='Before', steps='Step one\nStep two',
    )


def test_case_detail_exposes_write_scope_and_comment_attachment_flow_is_authorized():
    owner = User.objects.create_user(username='manual-owner')
    writer = User.objects.create_user(username='manual-writer')
    viewer = User.objects.create_user(username='manual-viewer')
    project = Project.objects.create(name='Manual project', owner=owner)
    ProjectMember.objects.create(project=project, user=writer, role='tester')
    ProjectMember.objects.create(project=project, user=viewer, role='viewer')
    testcase = _case(project, owner)

    viewer_client = APIClient()
    viewer_client.force_authenticate(viewer)
    listed = viewer_client.get('/api/testcases/').data['results'][0]
    detail = viewer_client.get(f'/api/testcases/{testcase.pk}/')
    assert listed['project']['can_write'] is False
    assert detail.data['project']['can_write'] is False
    denied_comment = viewer_client.post(
        f'/api/testcases/{testcase.pk}/comments/', {'content': 'Viewer comment'}, format='json',
    )
    denied_attachment = viewer_client.post(
        f'/api/testcases/{testcase.pk}/attachments/',
        {'name': 'evidence.txt', 'file': SimpleUploadedFile('evidence.txt', b'private')},
        format='multipart',
    )
    assert denied_comment.status_code == 403
    assert denied_attachment.status_code == 403

    writer_client = APIClient()
    writer_client.force_authenticate(writer)
    created_comment = writer_client.post(
        f'/api/testcases/{testcase.pk}/comments/', {'content': 'Writer note'}, format='json',
    )
    uploaded = writer_client.post(
        f'/api/testcases/{testcase.pk}/attachments/',
        {'name': 'evidence.txt', 'file': SimpleUploadedFile('evidence.txt', b'evidence')},
        format='multipart',
    )
    assert created_comment.status_code == 201, created_comment.data
    assert uploaded.status_code == 201, uploaded.data
    assert created_comment.data['author']['id'] == writer.pk
    attachment = TestCaseAttachment.objects.get(testcase=testcase)
    assert attachment.uploaded_by_id == writer.pk
    listing = writer_client.get(f'/api/testcases/{testcase.pk}/attachments/')
    assert [row['id'] for row in listing.data] == [attachment.pk]
    download = writer_client.get(
        f'/api/testcases/{testcase.pk}/attachments/{attachment.pk}/download/'
    )
    assert download.status_code == 200
    assert b''.join(download.streaming_content) == b'evidence'
    assert TestCaseComment.objects.filter(testcase=testcase, author=writer).count() == 1


def test_import_dispatch_failure_marks_record_terminal():
    owner = User.objects.create_user(username='manual-import-owner')
    project = Project.objects.create(name='Import project', owner=owner)
    client = APIClient()
    client.force_authenticate(owner)
    upload = SimpleUploadedFile('cases.xlsx', b'xlsx-data')

    from unittest.mock import patch
    with patch('apps.testcases.views.import_testcases_from_excel.delay', side_effect=RuntimeError('broker down')):
        client.raise_request_exception = False
        response = client.post(
            '/api/testcases/import-records/',
            {'project_id': project.pk, 'file': upload},
            format='multipart',
        )

    assert response.status_code == 503, response.data
    record = TestCaseImportRecord.objects.get(project=project)
    assert record.status == 'failed'
    assert record.completed_at is not None
    assert record.celery_task_id == ''
    assert record.error_message
