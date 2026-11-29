from io import BytesIO
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import include, path
from openpyxl import Workbook
from openpyxl.styles import PatternFill
from rest_framework.test import APIClient

from apps.projects.models import Project
from apps.testcases import services
from apps.testcases.models import TestCase, TestCaseImportRecord
from apps.testcases.services import TestCaseExcelImportService, TestCaseImportTemplateService
from apps.testcases.tasks import import_testcases_from_excel
from apps.users.models import User


urlpatterns = [path('api/testcases/', include('apps.testcases.urls'))]
pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def isolated_urls(settings):
    settings.ROOT_URLCONF = __name__


def make_client(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def workbook_bytes(rows, *, formatted_row=None, formatted_column=None):
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = '用例导入模板'
    worksheet.append(TestCaseImportTemplateService.HEADERS)
    for row in rows:
        worksheet.append(row)
    fill = PatternFill(fill_type='solid', fgColor='D9EAF7')
    if formatted_row is not None:
        worksheet.cell(row=formatted_row, column=1).fill = fill
    if formatted_column is not None:
        worksheet.cell(row=2, column=formatted_column).fill = fill
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


def create_import_record(project, user, content, import_no='review-import'):
    record = TestCaseImportRecord.objects.create(
        import_no=import_no, project=project, created_by=user,
    )
    record.import_file.save('cases.xlsx', ContentFile(content), save=True)
    return record


def with_xlsx_member(
    content,
    member_name,
    member_content,
    *,
    content_type=None,
    declared_part_name=None,
    include_member=True,
    shared_string_header=False,
):
    source = BytesIO(content)
    output = BytesIO()
    with ZipFile(source) as original, ZipFile(output, 'w', ZIP_DEFLATED) as rewritten:
        found = False
        for info in original.infolist():
            data = original.read(info.filename)
            if info.filename == member_name:
                data = member_content
                found = True
            if info.filename == '[Content_Types].xml' and content_type:
                manifest = ElementTree.fromstring(data)
                ElementTree.SubElement(
                    manifest,
                    '{http://schemas.openxmlformats.org/package/2006/content-types}Override',
                    {
                        'PartName': declared_part_name or f'/{member_name}',
                        'ContentType': content_type,
                    },
                )
                data = ElementTree.tostring(manifest, encoding='utf-8', xml_declaration=True)
            if info.filename == 'xl/worksheets/sheet1.xml' and shared_string_header:
                worksheet = ElementTree.fromstring(data)
                cell = next(
                    item for item in worksheet.iter()
                    if item.tag.rsplit('}', 1)[-1] == 'c' and item.attrib.get('r') == 'A1'
                )
                cell.set('t', 's')
                for child in list(cell):
                    if child.tag.rsplit('}', 1)[-1] in {'is', 'v'}:
                        cell.remove(child)
                ElementTree.SubElement(
                    cell,
                    '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}v',
                ).text = '0'
                data = ElementTree.tostring(worksheet, encoding='utf-8', xml_declaration=True)
            rewritten.writestr(info, data)
        if include_member and not found:
            rewritten.writestr(member_name, member_content)
    return output.getvalue()


def assert_preflight_rejects(record, message):
    with patch('apps.testcases.services.load_workbook') as loader:
        with pytest.raises(ValueError, match=message):
            TestCaseExcelImportService.import_record(record)
    loader.assert_not_called()
    assert not TestCase.objects.filter(project=record.project).exists()


def test_upload_rejects_oversized_xlsx_before_creating_storage_record():
    owner = User.objects.create_user(username='review-import-upload-owner')
    project = Project.objects.create(name='Upload budget project', owner=owner)
    client = make_client(owner)
    upload = SimpleUploadedFile('cases.xlsx', b'12345')

    with patch('apps.testcases.views.MAX_IMPORT_FILE_BYTES', 4), patch(
        'apps.testcases.views.import_testcases_from_excel.delay',
    ) as enqueue:
        response = client.post('/api/testcases/import-records/', {
            'project_id': project.pk, 'file': upload,
        }, format='multipart')

    assert response.status_code == 413, response.data
    assert not TestCaseImportRecord.objects.exists()
    enqueue.assert_not_called()


@pytest.mark.parametrize(
    ('budget_name', 'limit', 'formatted_row', 'formatted_column', 'message'),
    [
        ('MAX_XLSX_ROWS', 4, 5, None, '实际行数'),
        ('MAX_XLSX_COLUMNS', 8, None, 9, '实际列数'),
        ('MAX_XLSX_CELLS', 15, None, None, '实际单元格数量'),
    ],
)
def test_xlsx_actual_work_budgets_reject_before_any_case_write(
    budget_name, limit, formatted_row, formatted_column, message,
):
    owner = User.objects.create_user(username=f'review-import-{budget_name.lower()}')
    project = Project.objects.create(name=f'Import budget {budget_name}', owner=owner)
    content = workbook_bytes(
        [TestCaseImportTemplateService.SAMPLE_ROW],
        formatted_row=formatted_row,
        formatted_column=formatted_column,
    )
    record = create_import_record(project, owner, content, import_no=f'review-{budget_name.lower()}')

    with patch.object(services, budget_name, limit):
        with pytest.raises(ValueError, match=message):
            import_testcases_from_excel.run(record.pk)

    record.refresh_from_db()
    assert record.status == 'failed'
    assert message in record.error_message
    assert not TestCase.objects.filter(project=project).exists()


def test_xlsx_archive_expansion_is_bounded_and_worker_failure_is_explicit():
    owner = User.objects.create_user(username='review-import-zip-owner')
    project = Project.objects.create(name='ZIP budget project', owner=owner)
    record = create_import_record(
        project, owner, workbook_bytes([TestCaseImportTemplateService.SAMPLE_ROW]),
    )

    with patch.object(services, 'MAX_XLSX_EXPANDED_BYTES', 1):
        with pytest.raises(ValueError, match='展开后总数据量超出限制'):
            import_testcases_from_excel.run(record.pk)

    record.refresh_from_db()
    assert record.status == 'failed'
    assert '展开后总数据量超出限制' in record.error_message
    assert not TestCase.objects.filter(project=project).exists()


def test_zip_members_are_streamed_for_actual_expansion_validation():
    owner = User.objects.create_user(username='review-import-zip-stream-owner')
    project = Project.objects.create(name='ZIP stream project', owner=owner)
    record = create_import_record(
        project, owner, workbook_bytes([TestCaseImportTemplateService.SAMPLE_ROW]),
    )

    class TrackingZipFile(services.ZipFile):
        opened_members = 0

        def open(self, name, mode='r', pwd=None, *, force_zip64=False):
            type(self).opened_members += 1
            return super().open(name, mode, pwd, force_zip64=force_zip64)

    with patch.object(services, 'ZipFile', TrackingZipFile):
        TestCaseExcelImportService._validate_xlsx_archive(record.import_file.path)

    assert TrackingZipFile.opened_members > 0


def test_zip_member_count_is_bounded_before_workbook_parsing():
    owner = User.objects.create_user(username='review-import-member-count-owner')
    project = Project.objects.create(name='ZIP member project', owner=owner)
    record = create_import_record(
        project, owner, workbook_bytes([TestCaseImportTemplateService.SAMPLE_ROW]),
    )

    with patch.object(services, 'MAX_XLSX_MEMBERS', 1):
        with pytest.raises(ValueError, match='ZIP 成员数量超出限制'):
            TestCaseExcelImportService.import_record(record)

    assert not TestCase.objects.filter(project=project).exists()


def test_import_streams_rows_and_preserves_failure_report_for_partial_success():
    owner = User.objects.create_user(username='review-import-report-owner')
    project = Project.objects.create(name='Import report project', owner=owner)
    invalid_row = ['', 'precondition', 'steps', 'expected', 'medium', 'functional', '', 'bad.case']
    valid_row = list(TestCaseImportTemplateService.SAMPLE_ROW)
    valid_row[6] = ''
    content = workbook_bytes([valid_row, invalid_row])
    record = create_import_record(project, owner, content, import_no='review-report-import')
    original_loader = services.load_workbook

    with patch(
        'apps.testcases.services.load_workbook',
        side_effect=lambda *args, **kwargs: original_loader(*args, **kwargs),
    ) as loader:
        result = import_testcases_from_excel.run(record.pk)

    record.refresh_from_db()
    assert loader.call_args.kwargs['read_only'] is True
    assert result['status'] == 'partial_success', record.error_message
    assert result['success_count'] == 1
    assert result['failed_count'] == 1
    assert record.failure_details[0]['row_number'] == 3
    assert record.failure_report_file
    assert TestCase.objects.filter(project=project).count() == 1


def test_non_zip_payload_is_rejected_by_worker_without_partial_import():
    owner = User.objects.create_user(username='review-import-invalid-zip-owner')
    project = Project.objects.create(name='Invalid archive project', owner=owner)
    record = create_import_record(project, owner, b'not an xlsx archive')

    with pytest.raises(ValueError, match='有效的 XLSX'):
        TestCaseExcelImportService.import_record(record)

    assert not TestCase.objects.filter(project=project).exists()


def test_shared_string_entry_budget_checks_all_unreferenced_declared_parts_before_openpyxl():
    owner = User.objects.create_user(username='review-shared-string-count-owner')
    project = Project.objects.create(name='Shared string count project', owner=owner)
    primary_strings = (
        b'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        b'<si><t>first unreferenced value</t></si></sst>'
    )
    second_strings = (
        b'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        b'<si><t>second unreferenced value</t></si></sst>'
    )
    content = with_xlsx_member(
        workbook_bytes([TestCaseImportTemplateService.SAMPLE_ROW]),
        'xl/primary-strings.xml',
        primary_strings,
        content_type=services.XLSX_SHARED_STRINGS_CONTENT_TYPE,
    )
    content = with_xlsx_member(
        content,
        'xl/alternate-strings.xml',
        second_strings,
        content_type=services.XLSX_SHARED_STRINGS_CONTENT_TYPE,
    )
    record = create_import_record(project, owner, content, import_no='review-shared-count')

    with patch.object(services, 'MAX_XLSX_SHARED_STRING_ITEMS', 1):
        assert_preflight_rejects(record, '共享字符串 数量超出限制')


def test_shared_string_text_budget_counts_rich_text_runs_incrementally():
    owner = User.objects.create_user(username='review-shared-string-text-owner')
    project = Project.objects.create(name='Shared string text project', owner=owner)
    shared_strings = (
        b'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        b'<si><r><t>rich</t></r><r><t>text</t></r></si></sst>'
    )
    content = with_xlsx_member(
        workbook_bytes([TestCaseImportTemplateService.SAMPLE_ROW]),
        'xl/sharedStrings.xml',
        shared_strings,
        content_type=services.XLSX_SHARED_STRINGS_CONTENT_TYPE,
    )
    record = create_import_record(project, owner, content, import_no='review-shared-text')

    with patch.object(services, 'MAX_XLSX_SHARED_STRING_CHARS', 6):
        assert_preflight_rejects(record, '共享字符串 文本量超出限制')


def test_shared_string_parse_work_budget_is_enforced_incrementally():
    owner = User.objects.create_user(username='review-shared-string-work-owner')
    project = Project.objects.create(name='Shared string work project', owner=owner)
    shared_strings = (
        b'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        b'<si><t>text</t></si></sst>'
    )
    content = with_xlsx_member(
        workbook_bytes([TestCaseImportTemplateService.SAMPLE_ROW]),
        'xl/sharedStrings.xml',
        shared_strings,
        content_type=services.XLSX_SHARED_STRINGS_CONTENT_TYPE,
    )
    record = create_import_record(project, owner, content, import_no='review-shared-work')

    with patch.object(services, 'MAX_XLSX_SHARED_STRING_PARSE_WORK', 15):
        assert_preflight_rejects(record, '共享字符串 XML 解析工作量超出限制')


def test_malformed_shared_strings_are_rejected_before_openpyxl():
    owner = User.objects.create_user(username='review-shared-string-xml-owner')
    project = Project.objects.create(name='Shared string XML project', owner=owner)
    content = with_xlsx_member(
        workbook_bytes([TestCaseImportTemplateService.SAMPLE_ROW]),
        'xl/sharedStrings.xml',
        b'<sst><si><t>broken</si></sst>',
        content_type=services.XLSX_SHARED_STRINGS_CONTENT_TYPE,
    )
    record = create_import_record(project, owner, content, import_no='review-shared-xml')

    assert_preflight_rejects(record, '共享字符串 XML 格式无效')


def test_style_record_budget_is_checked_before_openpyxl():
    owner = User.objects.create_user(username='review-style-record-owner')
    project = Project.objects.create(name='Style record project', owner=owner)
    record = create_import_record(
        project,
        owner,
        workbook_bytes([TestCaseImportTemplateService.SAMPLE_ROW]),
        import_no='review-style-records',
    )

    with patch.object(services, 'MAX_XLSX_STYLE_RECORDS', 1):
        assert_preflight_rejects(record, '样式记录 数量超出限制')


def test_renamed_shared_strings_are_loaded_for_legal_import():
    owner = User.objects.create_user(username='review-renamed-shared-string-valid-owner')
    project = Project.objects.create(name='Renamed shared string valid project', owner=owner)
    shared_strings = (
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<si><t>用例标题*</t></si></sst>'
    ).encode('utf-8')
    valid_row = list(TestCaseImportTemplateService.SAMPLE_ROW)
    valid_row[6] = ''
    content = with_xlsx_member(
        workbook_bytes([valid_row]),
        'xl/alternate-strings.xml',
        shared_strings,
        content_type=services.XLSX_SHARED_STRINGS_CONTENT_TYPE,
        shared_string_header=True,
    )
    record = create_import_record(project, owner, content, import_no='review-renamed-valid')

    result = TestCaseExcelImportService.import_record(record)

    assert result.success_count == 1
    assert TestCase.objects.filter(project=project, title='用户登录成功校验').exists()


@pytest.mark.parametrize(
    ('declared_part_name', 'include_member', 'message'),
    [
        ('xl/alternate-strings.xml', True, '部件路径无效'),
        ('/xl/missing-strings.xml', False, '部件不存在'),
        ('/xl/../alternate-strings.xml', False, '部件路径无效'),
    ],
)
def test_shared_strings_manifest_paths_must_be_absolute_safe_and_present(
    declared_part_name, include_member, message,
):
    suffix = declared_part_name.replace('/', '-')
    owner = User.objects.create_user(username=f'review-shared-string-path-{suffix}')
    project = Project.objects.create(name=f'Shared string path project {suffix}', owner=owner)
    content = with_xlsx_member(
        workbook_bytes([TestCaseImportTemplateService.SAMPLE_ROW]),
        'xl/alternate-strings.xml',
        b'<sst/>',
        content_type=services.XLSX_SHARED_STRINGS_CONTENT_TYPE,
        declared_part_name=declared_part_name,
        include_member=include_member,
    )
    record = create_import_record(project, owner, content, import_no=f'review-shared-path-{suffix}')

    assert_preflight_rejects(record, f'共享字符串{message}')
