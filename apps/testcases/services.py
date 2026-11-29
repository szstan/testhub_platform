from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePosixPath
from typing import Dict, List, Optional
from xml.sax import SAXException
from xml.sax.handler import ContentHandler
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile

from defusedxml.common import DefusedXmlException
from defusedxml.sax import parse as safe_sax_parse

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

from apps.projects.access import user_can_write_project
from apps.users.models import User
from apps.versions.models import Version

from .models import TestCase, TestCaseImportRecord
from .revisions import record_test_case_revision


TEMPLATE_VERSION = 'v1'
TEMPLATE_SHEET_NAME = '用例导入模板'
INSTRUCTION_SHEET_NAME = '填写说明'
MAX_IMPORT_FILE_BYTES = 10 * 1024 * 1024
MAX_XLSX_CELL_CHARACTERS = 32767
MAX_XLSX_MEMBERS = 2048
MAX_XLSX_MEMBER_BYTES = 64 * 1024 * 1024
MAX_XLSX_EXPANDED_BYTES = 128 * 1024 * 1024
MAX_XLSX_COMPRESSION_RATIO = 1000
MAX_XLSX_SHEETS = 16
MAX_XLSX_ROWS = 100_000
MAX_XLSX_COLUMNS = 128
MAX_XLSX_CELLS = 1_000_000
MAX_XLSX_SHARED_STRING_ITEMS = 100_000
MAX_XLSX_SHARED_STRING_CHARS = 16 * 1024 * 1024
MAX_XLSX_SHARED_STRING_PARSE_WORK = 1_000_000
MAX_XLSX_STYLE_RECORDS = 20_000
MAX_XLSX_STYLES_TEXT_CHARS = 1 * 1024 * 1024
MAX_XLSX_STYLES_PARSE_WORK = 200_000
MAX_XLSX_XML_DEPTH = 64
XLSX_SHARED_STRINGS_CONTENT_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml'
MAX_XLSX_CONTENT_TYPES_TEXT_CHARS = 1024 * 1024
MAX_XLSX_CONTENT_TYPES_PARSE_WORK = 500_000


class _XlsxXmlBudgetHandler(ContentHandler):
    def __init__(self, label, record_tags, max_records, max_text_chars, max_parse_work):
        super().__init__()
        self.label = label
        self.record_tags = record_tags
        self.max_records = max_records
        self.max_text_chars = max_text_chars
        self.max_parse_work = max_parse_work
        self.depth = 0
        self.records = 0
        self.text_chars = 0
        self.parse_work = 0

    def _consume_work(self, amount):
        self.parse_work += amount
        if self.parse_work > self.max_parse_work:
            raise ValueError(f'{self.label} XML 解析工作量超出限制')

    def startElement(self, name, attrs):
        self.depth += 1
        if self.depth > MAX_XLSX_XML_DEPTH:
            raise ValueError(f'{self.label} XML 嵌套深度超出限制')
        local_name = name.rsplit(':', 1)[-1]
        if local_name in self.record_tags:
            self.records += 1
            if self.records > self.max_records:
                raise ValueError(f'{self.label} 数量超出限制')
        self._consume_work(
            1 + len(name) + sum(len(key) + len(value) for key, value in attrs.items())
        )

    def endElement(self, name):
        self.depth -= 1
        self._consume_work(1 + len(name))

    def characters(self, content):
        self.text_chars += len(content)
        if self.text_chars > self.max_text_chars:
            raise ValueError(f'{self.label} 文本量超出限制')
        self._consume_work(1 + len(content))


class _XlsxContentTypesHandler(_XlsxXmlBudgetHandler):
    def __init__(self):
        super().__init__(
            'Excel 内容类型清单',
            {'Override'},
            MAX_XLSX_MEMBERS,
            MAX_XLSX_CONTENT_TYPES_TEXT_CHARS,
            MAX_XLSX_CONTENT_TYPES_PARSE_WORK,
        )
        self.shared_string_parts = []

    def startElement(self, name, attrs):
        super().startElement(name, attrs)
        if (
            name.rsplit(':', 1)[-1] == 'Override'
            and attrs.get('ContentType') == XLSX_SHARED_STRINGS_CONTENT_TYPE
        ):
            self.shared_string_parts.append(attrs.get('PartName'))


@dataclass
class ImportSummary:
    total_rows: int
    success_count: int
    failed_count: int
    skip_count: int
    failure_details: List[dict]


class TestCaseImportTemplateService:
    HEADERS = [
        '用例标题*',
        '前置条件',
        '操作步骤*',
        '预期结果*',
        '优先级',
        '测试类型',
        '关联版本',
        '外部引用标识',
    ]

    SAMPLE_ROW = [
        '用户登录成功校验',
        '用户已注册且账号状态正常',
        '1. 打开登录页\n2. 输入正确用户名和密码\n3. 点击登录按钮',
        '页面跳转到首页，并显示登录成功信息',
        '高',
        '功能测试',
        'V1.0,V1.1',
        'checkout.login',
    ]

    INSTRUCTIONS = [
        ['模板版本', TEMPLATE_VERSION],
        ['说明', '请勿修改表头名称，按模板字段填写并上传'],
        ['默认处理', '模板中未提供的字段将使用系统默认值：描述为空、状态=draft(草稿)、标签=[]、指派人为空'],
        ['用例标题*', '必填，测试用例标题，建议唯一且明确'],
        ['前置条件', '可选'],
        ['操作步骤*', '必填，支持多行文本'],
        ['预期结果*', '必填，支持多行文本'],
        ['优先级', '可选，支持中文或英文：低/中/高/紧急 或 low/medium/high/critical；默认 medium(中)'],
        ['测试类型', '可选，支持中文或英文：功能测试/集成测试/API测试/UI测试/性能测试/安全测试 或 functional/integration/api/ui/performance/security；默认 functional(功能测试)'],
        ['中英文示例', '优先级示例：高 或 high；测试类型示例：功能测试 或 functional'],
        ['关联版本', '可选，填写当前项目下的版本名称，多个版本用英文逗号分隔'],
        ['外部引用标识', '可选，供 Git/CI/自动化结果稳定关联；同一项目内必须唯一'],
        ['关联项目', '上传时由页面选择，不需要在 Excel 中填写'],
    ]

    @classmethod
    def build_template(cls) -> BytesIO:
        workbook = Workbook()
        worksheet = workbook.active
        worksheet.title = TEMPLATE_SHEET_NAME
        worksheet.append(cls.HEADERS)
        worksheet.append(cls.SAMPLE_ROW)

        header_fill = PatternFill(fill_type='solid', fgColor='D9EAF7')
        required_fill = PatternFill(fill_type='solid', fgColor='FDE2E2')
        header_font = Font(bold=True)

        for index, header in enumerate(cls.HEADERS, start=1):
            cell = worksheet.cell(row=1, column=index)
            cell.font = header_font
            cell.fill = required_fill if header.endswith('*') else header_fill
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)

        for row in worksheet.iter_rows(min_row=2, max_row=2):
            for cell in row:
                cell.alignment = Alignment(vertical='top', wrap_text=True)

        column_widths = [24, 24, 40, 34, 14, 18, 22, 24]
        for idx, width in enumerate(column_widths, start=1):
            worksheet.column_dimensions[chr(64 + idx)].width = width

        instruction_sheet = workbook.create_sheet(INSTRUCTION_SHEET_NAME)
        for row in cls.INSTRUCTIONS:
            instruction_sheet.append(row)
        instruction_sheet.column_dimensions['A'].width = 22
        instruction_sheet.column_dimensions['B'].width = 80
        for row in instruction_sheet.iter_rows():
            for cell in row:
                cell.alignment = Alignment(vertical='top', wrap_text=True)
        for cell in instruction_sheet[1]:
            cell.font = header_font
            cell.fill = header_fill

        output = BytesIO()
        workbook.save(output)
        output.seek(0)
        return output


class TestCaseExcelImportService:
    PRIORITY_MAP = {
        'low': 'low', '低': 'low',
        'medium': 'medium', '中': 'medium',
        'high': 'high', '高': 'high',
        'critical': 'critical', '紧急': 'critical',
    }
    STATUS_MAP = {
        'draft': 'draft', '草稿': 'draft',
        'active': 'active', '激活': 'active',
        'deprecated': 'deprecated', '废弃': 'deprecated',
    }
    TEST_TYPE_MAP = {
        'functional': 'functional', '功能测试': 'functional',
        'integration': 'integration', '集成测试': 'integration',
        'api': 'api', 'API测试': 'api',
        'ui': 'ui', 'UI测试': 'ui',
        'performance': 'performance', '性能测试': 'performance',
        'security': 'security', '安全测试': 'security',
    }

    HEADER_ALIASES = {
        '用例标题*': 'title',
        '标题*': 'title',
        '前置条件': 'preconditions',
        '操作步骤*': 'steps',
        '预期结果*': 'expected_result',
        '优先级': 'priority',
        '测试类型': 'test_type',
        '关联版本': 'versions',
        '外部引用标识': 'external_ref',
    }
    EXPECTED_HEADER_FIELDS = [
        'title',
        'preconditions',
        'steps',
        'expected_result',
        'priority',
        'test_type',
        'versions',
    ]

    @classmethod
    def _validate_xlsx_archive(cls, file_path: str) -> None:
        if os.path.getsize(file_path) > MAX_IMPORT_FILE_BYTES:
            raise ValueError(f'Excel 文件不能超过 {MAX_IMPORT_FILE_BYTES} bytes')
        required_members = {'[Content_Types].xml', 'xl/workbook.xml'}
        try:
            with ZipFile(file_path) as archive:
                members = archive.infolist()
                if not members or len(members) > MAX_XLSX_MEMBERS:
                    raise ValueError('Excel ZIP 成员数量超出限制')
                names = set()
                declared_total = 0
                for info in members:
                    name = info.filename
                    parts = PurePosixPath(name).parts
                    if (
                        not name or name.startswith('/') or '\\' in name or ':' in name
                        or '..' in parts or name in names
                    ):
                        raise ValueError('Excel ZIP 成员路径无效')
                    names.add(name)
                    if info.flag_bits & 0x1:
                        raise ValueError('不支持加密的 Excel 文件')
                    if info.compress_type not in {ZIP_STORED, ZIP_DEFLATED}:
                        raise ValueError('Excel ZIP 压缩格式不受支持')
                    if info.is_dir():
                        continue
                    if info.file_size > MAX_XLSX_MEMBER_BYTES:
                        raise ValueError('Excel ZIP 单个成员展开后超出限制')
                    if info.file_size / max(info.compress_size, 1) > MAX_XLSX_COMPRESSION_RATIO:
                        raise ValueError('Excel ZIP 压缩比例超出限制')
                    declared_total += info.file_size
                    if declared_total > MAX_XLSX_EXPANDED_BYTES:
                        raise ValueError('Excel ZIP 展开后总数据量超出限制')
                if not required_members.issubset(names):
                    raise ValueError('文件不是有效的 XLSX 工作簿')

                actual_total = 0
                for info in members:
                    if info.is_dir():
                        continue
                    actual_member = 0
                    with archive.open(info) as member:
                        while True:
                            chunk = member.read(64 * 1024)
                            if not chunk:
                                break
                            actual_member += len(chunk)
                            actual_total += len(chunk)
                            if actual_member > MAX_XLSX_MEMBER_BYTES:
                                raise ValueError('Excel ZIP 单个成员实际展开后超出限制')
                            if actual_total > MAX_XLSX_EXPANDED_BYTES:
                                raise ValueError('Excel ZIP 实际展开后总数据量超出限制')
                    if actual_member != info.file_size:
                        raise ValueError('Excel ZIP 成员长度无效')

                shared_string_items = 0
                shared_string_chars = 0
                shared_string_work = 0
                for member_name in cls._shared_string_members(archive, names):
                    item_count, text_chars, parse_work = cls._validate_preloaded_xml(
                        archive,
                        member_name,
                        label='Excel 共享字符串',
                        record_tags={'si'},
                        max_records=MAX_XLSX_SHARED_STRING_ITEMS - shared_string_items,
                        max_text_chars=MAX_XLSX_SHARED_STRING_CHARS - shared_string_chars,
                        max_parse_work=MAX_XLSX_SHARED_STRING_PARSE_WORK - shared_string_work,
                    )
                    shared_string_items += item_count
                    shared_string_chars += text_chars
                    shared_string_work += parse_work
                if 'xl/styles.xml' in names:
                    cls._validate_preloaded_xml(
                        archive,
                        'xl/styles.xml',
                        label='Excel 样式记录',
                        record_tags={
                            'numFmt', 'font', 'fill', 'border', 'xf',
                            'cellStyle', 'dxf', 'tableStyle',
                        },
                        max_records=MAX_XLSX_STYLE_RECORDS,
                        max_text_chars=MAX_XLSX_STYLES_TEXT_CHARS,
                        max_parse_work=MAX_XLSX_STYLES_PARSE_WORK,
                    )
        except (BadZipFile, EOFError, OSError, RuntimeError) as exc:
            raise ValueError('文件不是有效的 XLSX 工作簿') from exc

    @classmethod
    def _shared_string_members(cls, archive, member_names):
        handler = _XlsxContentTypesHandler()
        try:
            with archive.open('[Content_Types].xml') as source:
                safe_sax_parse(
                    source,
                    handler,
                    forbid_dtd=True,
                    forbid_entities=True,
                    forbid_external=True,
                )
        except (DefusedXmlException, SAXException, OSError, RuntimeError) as exc:
            raise ValueError('Excel 内容类型 XML 格式无效') from exc

        members = []
        seen = set()
        for part_name in handler.shared_string_parts:
            member_name = cls._validate_shared_string_part_name(part_name)
            if member_name not in member_names:
                raise ValueError('Excel 共享字符串部件不存在')
            if archive.getinfo(member_name).is_dir():
                raise ValueError('Excel 共享字符串部件路径无效')
            if member_name in seen:
                raise ValueError('Excel 共享字符串部件重复声明')
            seen.add(member_name)
            members.append(member_name)
        return members

    @staticmethod
    def _validate_shared_string_part_name(part_name):
        allowed_uri_chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~!$&'()*+,;=@/%"
        if (
            not isinstance(part_name, str)
            or not part_name.startswith('/')
            or part_name.startswith('//')
            or any(char not in allowed_uri_chars for char in part_name)
        ):
            raise ValueError('Excel 共享字符串部件路径无效')
        member_name = part_name[1:]
        parts = member_name.split('/')
        if (
            not member_name
            or any(part in {'', '.', '..'} for part in parts)
            or PurePosixPath(member_name).as_posix() != member_name
        ):
            raise ValueError('Excel 共享字符串部件路径无效')
        for match in re.finditer('%', member_name):
            if not re.fullmatch(r'[0-9A-Fa-f]{2}', member_name[match.start() + 1:match.start() + 3]):
                raise ValueError('Excel 共享字符串部件路径无效')
        return member_name

    @classmethod
    def _validate_preloaded_xml(
        cls, archive, member_name, *, label, record_tags, max_records,
        max_text_chars, max_parse_work,
    ):
        handler = _XlsxXmlBudgetHandler(
            label, record_tags, max_records, max_text_chars, max_parse_work,
        )
        try:
            with archive.open(member_name) as source:
                safe_sax_parse(
                    source,
                    handler,
                    forbid_dtd=True,
                    forbid_entities=True,
                    forbid_external=True,
                )
        except (DefusedXmlException, SAXException, OSError, RuntimeError) as exc:
            raise ValueError(f'{label} XML 格式无效') from exc
        return handler.records, handler.text_chars, handler.parse_work

    @classmethod
    def _validate_workbook_work(cls, workbook) -> int:
        if len(workbook.worksheets) > MAX_XLSX_SHEETS:
            raise ValueError('Excel 工作表数量超出限制')
        row_count = 0
        cell_count = 0
        import_rows = 0
        for worksheet in workbook.worksheets:
            worksheet.reset_dimensions()
            sheet_rows = 0
            for row in worksheet.iter_rows(values_only=True):
                row_count += 1
                sheet_rows += 1
                row_cells = len(row)
                cell_count += row_cells
                if row_count > MAX_XLSX_ROWS:
                    raise ValueError('Excel 实际行数超出限制')
                if row_cells > MAX_XLSX_COLUMNS:
                    raise ValueError('Excel 实际列数超出限制')
                if cell_count > MAX_XLSX_CELLS:
                    raise ValueError('Excel 实际单元格数量超出限制')
                if (
                    worksheet.title == TEMPLATE_SHEET_NAME and sheet_rows > 1
                    and any(cls._normalize_text(value) for value in row)
                ):
                    import_rows += 1
        return import_rows

    @classmethod
    def import_record(cls, record: TestCaseImportRecord) -> ImportSummary:
        if not user_can_write_project(record.created_by, record.project):
            raise PermissionError('项目写入权限已撤销')
        file_path = record.import_file.path
        cls._validate_xlsx_archive(file_path)
        workbook = load_workbook(file_path, read_only=True, data_only=True, keep_links=False)
        try:
            if TEMPLATE_SHEET_NAME not in workbook.sheetnames:
                raise ValueError(f'Excel 中缺少工作表: {TEMPLATE_SHEET_NAME}')
            total_rows = cls._validate_workbook_work(workbook)
            worksheet = workbook[TEMPLATE_SHEET_NAME]
            worksheet.reset_dimensions()
            header_row = next(worksheet.iter_rows(values_only=True), None)
            if header_row is None:
                raise ValueError('导入模板表头不匹配，请先下载最新模板后再导入')
            raw_headers = [cls._normalize_header(value) for value in header_row]
            effective_headers = [header for header in raw_headers if header]
            header_fields = [cls.HEADER_ALIASES.get(header) for header in effective_headers]

            allowed_fields = set(cls.EXPECTED_HEADER_FIELDS) | {'external_ref'}
            required_fields = [field for field in header_fields if field in cls.EXPECTED_HEADER_FIELDS]
            if (
                None in header_fields
                or any(field not in allowed_fields for field in header_fields)
                or required_fields != cls.EXPECTED_HEADER_FIELDS
                or len(header_fields) != len(set(header_fields))
            ):
                raise ValueError('导入模板表头不匹配，请先下载最新模板后再导入')

            success_count = 0
            failed_count = 0
            skip_count = 0
            failure_details: List[dict] = []
            version_map = {
                version.name: version
                for version in Version.objects.filter(projects=record.project).distinct()
            }

            worksheet.reset_dimensions()
            for index, row in enumerate(worksheet.iter_rows(min_row=2, values_only=True), start=2):
                if not any(cls._normalize_text(value) for value in row):
                    continue
                row_values = list(row[:len(header_fields)])
                row_data = {
                    field: cls._normalize_text(value)
                    for field, value in zip(header_fields, row_values)
                }

                error_messages = cls._validate_row(row_data, version_map)
                if error_messages:
                    failed_count += 1
                    failure_details.append({
                        'row_number': index,
                        'title': row_data.get('title', ''),
                        'errors': error_messages,
                    })
                    continue

                version_names = cls._split_csv(row_data.get('versions'))
                create_values = {
                    'project': record.project,
                    'title': row_data['title'],
                    'description': '',
                    'preconditions': row_data.get('preconditions', ''),
                    'steps': row_data['steps'],
                    'expected_result': row_data['expected_result'],
                    'priority': cls.PRIORITY_MAP.get(row_data.get('priority', '').lower(), 'medium'),
                    'status': 'draft',
                    'test_type': cls.TEST_TYPE_MAP.get(row_data.get('test_type', '').lower(), 'functional'),
                    'tags': [],
                    'author': record.created_by,
                    'assignee': None,
                }
                if row_data.get('external_ref'):
                    create_values['external_ref'] = row_data['external_ref']

                with transaction.atomic():
                    testcase = TestCase.objects.create(**create_values)
                    if version_names:
                        testcase.versions.set([version_map[name].id for name in version_names])
                    record_test_case_revision(testcase, record.created_by)

                success_count += 1
                record.progress = int(success_count / total_rows * 100) if total_rows else 100
                record.success_count = success_count
                record.failed_count = failed_count
                record.total_rows = total_rows
                record.save(update_fields=['progress', 'success_count', 'failed_count', 'total_rows', 'updated_at'])

            return ImportSummary(
                total_rows=total_rows,
                success_count=success_count,
                failed_count=failed_count,
                skip_count=skip_count,
                failure_details=failure_details,
            )
        finally:
            workbook.close()

    @classmethod
    def build_failure_report(cls, record: TestCaseImportRecord) -> Optional[ContentFile]:
        if not record.failure_details:
            return None

        workbook = Workbook()
        worksheet = workbook.active
        worksheet.title = '失败明细'
        worksheet.append(['行号', '标题', '失败原因'])
        marker = '... [truncated]'

        def bounded_cell_text(value):
            text = '' if value is None else str(value)
            if len(text) <= MAX_XLSX_CELL_CHARACTERS:
                return text
            return text[:MAX_XLSX_CELL_CHARACTERS - len(marker)] + marker

        for item in record.failure_details:
            worksheet.append([
                item.get('row_number'),
                bounded_cell_text(item.get('title', '')),
                bounded_cell_text('；'.join(item.get('errors', []))),
            ])

        for column in ('A', 'B', 'C'):
            worksheet.column_dimensions[column].width = 20 if column != 'C' else 80

        output = BytesIO()
        workbook.save(output)
        output.seek(0)
        return ContentFile(output.read(), name=f'{record.import_no}_failed_rows.xlsx')

    @classmethod
    def generate_import_no(cls) -> str:
        return f'IMP_{timezone.now().strftime("%Y%m%d%H%M%S")}_{uuid.uuid4().hex[:6].upper()}'

    @classmethod
    def _validate_row(cls, row_data: Dict[str, str], version_map: Dict[str, Version]) -> List[str]:
        field_labels = {
            'title': '用例标题',
            'preconditions': '前置条件',
            'steps': '操作步骤',
            'expected_result': '预期结果',
            'priority': '优先级',
            'test_type': '测试类型',
            'versions': '关联版本',
            'external_ref': '外部引用标识',
        }
        oversized_fields = [
            field_labels.get(field, field)
            for field, value in row_data.items()
            if len(value) > MAX_XLSX_CELL_CHARACTERS
        ]
        if oversized_fields:
            return [
                f'字段内容超过 Excel 单元格最大长度 {MAX_XLSX_CELL_CHARACTERS} 字符: '
                f'{", ".join(oversized_fields)}'
            ]

        errors = []
        if not row_data.get('title'):
            errors.append('标题不能为空')
        if not row_data.get('steps'):
            errors.append('操作步骤不能为空')
        if not row_data.get('expected_result'):
            errors.append('预期结果不能为空')

        priority = row_data.get('priority', '')
        if priority and priority.lower() not in cls.PRIORITY_MAP and priority not in cls.PRIORITY_MAP:
            errors.append(f'优先级无效: {priority}')

        test_type = row_data.get('test_type', '')
        if test_type and test_type.lower() not in cls.TEST_TYPE_MAP and test_type not in cls.TEST_TYPE_MAP:
            errors.append(f'测试类型无效: {test_type}')

        version_names = cls._split_csv(row_data.get('versions'))
        invalid_versions = [name for name in version_names if name not in version_map]
        if invalid_versions:
            errors.append(f'版本不存在: {", ".join(invalid_versions)}')

        return errors

    @staticmethod
    def _get_assignee(username: str) -> Optional[User]:
        if not username:
            return None
        return User.objects.filter(username=username).first()

    @staticmethod
    def _split_csv(text: str) -> List[str]:
        if not text:
            return []
        return [item.strip() for item in str(text).split(',') if item and item.strip()]

    @staticmethod
    def _normalize_text(value) -> str:
        if value is None:
            return ''
        return str(value).strip()

    @staticmethod
    def _normalize_header(value) -> str:
        text = TestCaseExcelImportService._normalize_text(value)
        if not text:
            return ''
        text = text.replace('\ufeff', '').replace('\u200b', '')
        return re.sub(r'\s+', '', text)
