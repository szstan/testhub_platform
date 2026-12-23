import json
from unittest.mock import patch

import pytest

from apps.executions import result_import as importer


def test_junit_budget_stops_before_large_or_malformed_tail(monkeypatch):
    monkeypatch.setattr(importer, 'MAX_CASES', 2)
    with patch.object(importer, 'ImportedCase', wraps=importer.ImportedCase) as build:
        with pytest.raises(importer.ResultImportError, match='最多支持 2'):
            importer.parse_junit(b'<testsuite><testcase/><testcase/><testcase/>' + b' ' * 65536)
        assert build.call_count == 2
    assert len(importer.parse_junit(b'<testsuite xmlns="urn:qa"><testcase/><testcase/></testsuite>')) == 2


@pytest.mark.parametrize('wrapper', [None, 'results', 'items'])
def test_allure_limit_before_decoding_large_result_lists(monkeypatch, wrapper):
    monkeypatch.setattr(importer, 'MAX_CASES', 2)
    rows = [{'name': 'comma, bracket [ and quote "', 'labels': [1, 2, 3], 'status': 'passed'}] * 2
    def make_payload():
        return json.dumps({wrapper: rows} if wrapper else rows).encode()
    assert len(importer.parse_allure(make_payload())) == 2
    rows.append({'name': 'one too many'})
    with patch.object(importer.json, 'loads', side_effect=AssertionError('oversized list materialized')):
        with pytest.raises(importer.ResultImportError, match='最多支持 2'):
            importer.parse_allure(make_payload())


@pytest.mark.parametrize('payload', [b'{"results":[]}', b'{"items":[]}', b'["bad', b'[' * 200 + b']' * 200])
def test_invalid_or_empty_allure_cannot_invent_a_case(payload):
    with pytest.raises(importer.ResultImportError):
        importer.parse_allure(payload)


def test_junit_dtd_is_not_needed_for_results():
    with pytest.raises(importer.ResultImportError):
        importer.parse_junit(b'<!DOCTYPE testsuite><testsuite><testcase/></testsuite>')
