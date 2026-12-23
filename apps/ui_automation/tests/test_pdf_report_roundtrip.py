"""Exercise actual ReportLab output, not just its import path."""
import pytest

from apps.requirement_analysis.pdf_worker import _load_pdf_reader
from apps.ui_automation.pdf_generator import AIReportPDFGenerator


@pytest.mark.parametrize('kind', ['summary', 'detailed', 'performance'])
def test_pdf_export_round_trip_and_literal_diagnostics(kind):
    report = AIReportPDFGenerator({
        'execution_details': {'case_name': 'PDF-TRIAL-84'},
        'overview': {'status': 'failed'},
        'detailed_steps': [{'step_number': 1, 'action': 'check', 'status': 'failed'}],
        'errors': [{'message': 'Expected <input> & <b>test</b>'}],
        'recommendations': ['Check <b>content</b> & retry'],
    }, report_type=kind)
    if kind == 'detailed':
        assert report._build_detailed_report()[-1].getPlainText().endswith('Expected <input> & <b>test</b>')
    if kind == 'performance':
        assert report._build_performance_report()[-1].getPlainText().endswith('Check <b>content</b> & retry')
    pdf = report.generate()
    assert pdf.getvalue().startswith(b'%PDF-')
    pages = _load_pdf_reader()(pdf).pages
    assert pages and 'PDF-TRIAL-84' in pages[0].extract_text()
