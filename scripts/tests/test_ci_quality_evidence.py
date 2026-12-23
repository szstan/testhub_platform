import json
from types import SimpleNamespace

import pytest
from scripts import ci_quality_loop as pilot


@pytest.mark.parametrize('change,expected', [({}, 'passed'), ({'total': 9}, 'failed'),
                                             ({'matched': 0}, 'failed'), ({'external_run_id': 'prior'}, 'failed')])
def test_require_consistent_execution_identity_and_import_counts(tmp_path, change, expected):
    xml = tmp_path / 'report.xml'
    xml.write_text('<testsuite tests="1"><testcase name="test"/></testsuite>', encoding='utf8')
    state = tmp_path / 'run-state.json'
    state.write_text(json.dumps({'schema_version': 1, 'report': pilot.analyze_junit(xml),
                                 'test_process': {'exit_code': 0, 'timed_out': False, 'exception': None},
                                 'identity': {'external_run_id': 'current'}}), encoding='utf8')
    response = tmp_path / 'import-response.json'
    response.write_text(json.dumps({'job_id': 42, 'external_run_id': 'current', 'total': 1, 'passed': 1,
                                    'skipped': 0, 'failed': 0, 'matched': 1, 'unmatched': 0, **change}), encoding='utf8')
    args = SimpleNamespace(state=state, response=response, exit_code=0, github_output=tmp_path / 'output',
                           stdout=tmp_path / 'gate', summary_file=tmp_path / 'summary', run_url='')
    pilot.record_import(args)
    assert json.loads(state.read_text(encoding='utf8'))['import']['status'] == expected
    args.stdout.write_text('{"passed":true}', encoding='utf8')
    pilot.record_gate(args)
    pilot.finalize(args)
    assert f'final_status={expected}' in args.github_output.read_text(encoding='utf8')


def test_reject_missing_failure_elements(tmp_path):
    xml = tmp_path / 'result.xml'
    xml.write_text('<testsuite tests="1" failures="1"><testcase name="x"/></testsuite>', encoding='utf8')
    with pytest.raises(pilot.ReportError, match='inconsistent_outcomes'):
        pilot.analyze_junit(xml)
