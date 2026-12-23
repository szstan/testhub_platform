import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import include, path
from drf_spectacular.generators import SchemaGenerator
from rest_framework.test import APIClient

from apps.projects.models import Project
from apps.testcases.models import TestCase as ManualTestCase
from apps.testcases.models import TestCaseAttachment as ManualTestCaseAttachment


pytestmark = pytest.mark.django_db
User = get_user_model()
XLSX_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
urlpatterns = [path('api/testcases/', include('apps.testcases.urls'))]


def _schema():
    return SchemaGenerator(patterns=urlpatterns).get_schema(request=None, public=True)


def _path(schema, route):
    matches = [key for key in schema['paths'] if key.strip('/') == route.strip('/')]
    assert len(matches) == 1, f'expected one path for {route}; generated: {sorted(schema["paths"])}'
    return schema['paths'][matches[0]]


def _resolve(schema, node):
    while '$ref' in node:
        _, _, component, name = node['$ref'].split('/', 3)
        node = schema['components'][component][name]
    return node


def _assert_authenticated(schema, operation):
    assert operation.get('security') or schema.get('security')


def test_testcase_sync_and_attachment_schemas_cover_real_contracts():
    schema = _schema()

    sync = _path(schema, '/api/testcases/sync-profiles/{id}/sync/')['post']
    assert 'requestBody' not in sync
    sync_response = _resolve(schema, sync['responses']['202']['content']['application/json']['schema'])
    assert {'profile_id', 'task_id', 'status'} <= set(sync_response['properties'])
    assert {'404', '409', '503'} <= set(sync['responses'])
    _assert_authenticated(schema, sync)

    attachment_ops = _path(schema, '/api/testcases/{id}/attachments/')
    listed = _resolve(
        schema,
        attachment_ops['get']['responses']['200']['content']['application/json']['schema'],
    )
    assert listed['type'] == 'array'
    assert 'name' in _resolve(schema, listed['items'])['properties']

    upload = attachment_ops['post']
    request_content = upload['requestBody']['content']
    assert list(request_content) == ['multipart/form-data']
    upload_fields = _resolve(schema, request_content['multipart/form-data']['schema'])['properties']
    assert {'file', 'name'} <= set(upload_fields)
    assert upload_fields['file']['format'] == 'binary'
    assert upload['responses']['201']['content']['application/json']['schema']
    _assert_authenticated(schema, upload)

    download = _path(
        schema, '/api/testcases/{id}/attachments/{attachment_id}/download/'
    )['get']
    media = download['responses']['200']['content']
    assert '*/*' in media
    assert media['*/*']['schema']['format'] == 'binary'
    assert '404' in download['responses']
    _assert_authenticated(schema, download)


def test_testcase_excel_download_schemas_use_binary_xlsx_media_type():
    schema = _schema()
    for route in (
        '/api/testcases/import/template/',
        '/api/testcases/import-records/{id}/failure-report/',
    ):
        operation = _path(schema, route)['get']
        content = operation['responses']['200']['content']
        assert list(content) == [XLSX_MIME]
        assert content[XLSX_MIME]['schema']['format'] == 'binary'
        _assert_authenticated(schema, operation)
    assert '404' in _path(
        schema, '/api/testcases/import-records/{id}/failure-report/'
    )['get']['responses']


def test_attachment_upload_and_download_preserve_auth_and_runtime_media_types(settings, tmp_path):
    settings.ROOT_URLCONF = __name__
    settings.MEDIA_ROOT = str(tmp_path)
    user = User.objects.create_user(username='schema-attachment-owner')
    project = Project.objects.create(name='Schema attachment project', owner=user)
    testcase = ManualTestCase.objects.create(
        project=project, author=user, title='Attachment schema case', expected_result='ok',
    )
    client = APIClient()
    attachment_url = f'/api/testcases/{testcase.pk}/attachments/'

    assert client.post(attachment_url, {}).status_code == 401
    client.force_authenticate(user=user)
    uploaded = client.post(attachment_url, {
        'file': SimpleUploadedFile('evidence.bin', b'attachment-body'),
        'name': 'evidence.bin',
    }, format='multipart')
    assert uploaded.status_code == 201, uploaded.data
    attachment = ManualTestCaseAttachment.objects.get(testcase=testcase)

    downloaded = client.get(f'{attachment_url}{attachment.pk}/download/')
    assert downloaded.status_code == 200
    assert downloaded['Content-Type'] == 'application/octet-stream'
    assert b''.join(downloaded.streaming_content) == b'attachment-body'
    downloaded.close()

    template = client.get('/api/testcases/import/template/')
    assert template.status_code == 200
    assert template['Content-Type'] == XLSX_MIME
    template.close()
