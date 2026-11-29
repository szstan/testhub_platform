from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile
from xml.etree import ElementTree

import pytest
from django.core.files.base import ContentFile
from openpyxl import Workbook, load_workbook

from apps.projects.models import Project as ProjectModel
from apps.testcases.models import TestCase as CaseModel, TestCaseImportRecord as ImportRecordModel
from apps.testcases.services import (
    MAX_XLSX_CELL_CHARACTERS,
    TestCaseExcelImportService as ExcelImportService,
    TestCaseImportTemplateService as ImportTemplateService,
)
from apps.users.models import User as UserModel


pytestmark = pytest.mark.django_db

MAIN_NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
NS = {'main': MAIN_NS}


def xlsx_with_expected_result(value):
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = '用例导入模板'
    worksheet.append(ImportTemplateService.HEADERS)
    worksheet.append(['Long cell case', 'ready', 'click submit', 'within limit', '高', '功能测试', '', ''])
    output = BytesIO()
    workbook.save(output)
    workbook.close()

    source = ZipFile(BytesIO(output.getvalue()))
    rewritten = BytesIO()
    with ZipFile(rewritten, 'w', ZIP_DEFLATED) as target:
        for member in source.infolist():
            content = source.read(member.filename)
            if member.filename == 'xl/worksheets/sheet1.xml':
                root = ElementTree.fromstring(content)
                cell = root.find('.//main:c[@r="D2"]', NS)
                cell.attrib['t'] = 'inlineStr'
                for child in list(cell):
                    cell.remove(child)
                inline_string = ElementTree.SubElement(cell, f'{{{MAIN_NS}}}is')
                text = ElementTree.SubElement(inline_string, f'{{{MAIN_NS}}}t')
                text.text = value
                content = ElementTree.tostring(root, encoding='utf-8', xml_declaration=True)
            target.writestr(member, content)
    source.close()
    return rewritten.getvalue()


def create_record(project, owner, content, import_no):
    record = ImportRecordModel.objects.create(
        import_no=import_no,
        project=project,
        created_by=owner,
    )
    record.import_file.save('oversized.xlsx', ContentFile(content), save=True)
    return record


def test_import_rejects_over_limit_cell_without_creating_a_truncated_case():
    owner = UserModel.objects.create_user(username='analogy-long-cell-owner')
    project = ProjectModel.objects.create(name='Long XLSX cell project', owner=owner)
    record = create_record(
        project,
        owner,
        xlsx_with_expected_result('x' * (MAX_XLSX_CELL_CHARACTERS + 1)),
        'analogy-long-cell-import',
    )

    summary = ExcelImportService.import_record(record)

    assert summary.success_count == 0
    assert summary.failed_count == 1
    assert '32767' in summary.failure_details[0]['errors'][0]
    assert not CaseModel.objects.filter(project=project).exists()


def test_import_round_trips_literal_br_and_csv_like_text():
    owner = UserModel.objects.create_user(username='analogy-text-fidelity-owner')
    project = ProjectModel.objects.create(name='Text fidelity project', owner=owner)
    expected = 'literal <br>, "quoted"\nsecond line'
    record = create_record(
        project,
        owner,
        xlsx_with_expected_result(expected),
        'analogy-text-fidelity-import',
    )

    summary = ExcelImportService.import_record(record)

    assert summary.success_count == 1
    imported = CaseModel.objects.get(project=project)
    assert imported.expected_result == expected


def test_failure_report_marks_unavoidable_legacy_cell_truncation():
    record = ImportRecordModel(failure_details=[{
        'row_number': 2,
        'title': 'Long error',
        'errors': ['x' * 33000],
    }])

    report = ExcelImportService.build_failure_report(record)
    workbook = load_workbook(BytesIO(report.read()), read_only=True, data_only=True)
    value = workbook['失败明细']['C2'].value
    workbook.close()

    assert len(value) == MAX_XLSX_CELL_CHARACTERS
    assert value.endswith('... [truncated]')
