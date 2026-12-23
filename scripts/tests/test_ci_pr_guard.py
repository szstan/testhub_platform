"""Offline contracts for the two hosted PR/MR entrypoints. Never run a candidate."""
import os
from pathlib import Path

import pytest
import yaml

from scripts import ci_pr_guard as guard
from scripts.ci_mysql_regression import MYSQL_TESTS

ROOT = Path(__file__).resolve().parents[2]


def test_pr_uses_separate_pinned_policy_and_never_installs_candidate_requirements():
    text = (ROOT / '.github/workflows/pr-quality-feedback.yml').read_text(encoding='utf8')
    doc = yaml.safe_load(text)
    job = doc['jobs']['pr-quality-feedback']
    assert 'pull_request_target' not in text and 'secrets.' not in text
    assert doc['permissions'] == {'contents': 'read'} and job['runs-on'] == 'ubuntu-24.04'
    assert 'TESTHUB_PR_FEEDBACK_ENABLED' in job['if']
    checkouts = [step['with'] for step in job['steps'] if 'checkout@' in step.get('uses', '')]
    assert {s['path']: s['ref'] for s in checkouts} == {
        'policy': '${{ github.event.pull_request.base.sha }}',
        'candidate': '${{ github.event.pull_request.head.sha }}',
    }
    assert all(s['persist-credentials'] is False for s in checkouts)
    install, check = [s for s in job['steps'] if 'run' in s]
    assert install['working-directory'] == 'policy'
    assert 'python -I policy/scripts/ci_pr_guard.py' in check['run']
    assert 'candidate/scripts' not in check['run']


def test_mr_disallows_forks_protected_sources_or_unknown_protection_state():
    text = (ROOT / 'scripts/ci-templates/gitlab-pr-quality-feedback.yml').read_text(encoding='utf8')
    job = yaml.safe_load(text)['testhub-pr-quality-feedback']
    cond = job['rules'][0]['if']
    for required in ('TESTHUB_PR_FEEDBACK_ENABLED == "true"',
                     'CI_MERGE_REQUEST_SOURCE_PROJECT_ID == $CI_PROJECT_ID',
                     'CI_MERGE_REQUEST_PROJECT_ID == $CI_PROJECT_ID',
                     'CI_MERGE_REQUEST_SOURCE_BRANCH_PROTECTED == "false"',
                     'CI_MERGE_REQUEST_TARGET_BRANCH_PROTECTED == "true"',
                     'CI_COMMIT_REF_PROTECTED == "false"'):
        assert required in cond
    assert '||' not in cond and job['rules'][-1] == {'when': 'never'}
    shell = job['script'][0]
    assert 'git archive "$CI_MERGE_REQUEST_DIFF_BASE_SHA"' in shell
    assert 'env -i' in shell and 'cd "$isolated/policy"' in shell
    assert 'python -I scripts/ci_pr_guard.py' in shell


def test_arbitrary_project_variables_do_not_enter_candidate(tmp_path, monkeypatch):
    monkeypatch.setenv('UNRELATED_PROJECT_CONFIGURATION', 'fixture')
    monkeypatch.setenv('TESTHUB_CI_SCRATCH', 'untrusted-parent-path')
    env = guard.candidate_env(tmp_path)
    assert set(env) == {'HOME', 'TMPDIR', 'PATH', 'PYTHONDONTWRITEBYTECODE', 'PYTHONUTF8',
                        'ANALYTICS_ENABLED', 'APP_ENV', 'DJANGO_SETTINGS_MODULE', 'TESTHUB_CI_SCRATCH'}
    assert env['HOME'] == env['TMPDIR'] == env['TESTHUB_CI_SCRATCH'] == str(tmp_path)


def test_candidate_cannot_replace_required_test_or_pytest_configuration(tmp_path, monkeypatch):
    source, policy, dest = [tmp_path / name for name in ('candidate', 'policy', 'stage')]
    source.mkdir(); policy.mkdir()
    for path, value in [('test_required.py', 'def test_review(): pass'), ('pytest.ini', '[pytest]'), ('conftest.py', '# base')]:
        (policy / path).write_text(value, encoding='utf8')
        (source / path).write_text('# candidate', encoding='utf8')
    (source / 'project.py').write_text('value=1', encoding='utf8')
    paths = [p.name for p in source.iterdir()]
    monkeypatch.setattr(guard.subprocess, 'check_output', lambda *a, **kw: os.fsencode('\0'.join(paths)))
    guard.stage_tree(source.resolve(), policy.resolve(), dest, ['test_required.py'])
    assert (dest / 'project.py').read_bytes() == (source / 'project.py').read_bytes()
    for path in ('test_required.py', 'pytest.ini', 'conftest.py'):
        assert (dest / path).read_bytes() == (policy / path).read_bytes()
    xml = b'<testsuite><testcase classname="test_required" name="test_review[param]"/></testsuite>'
    guard.verify_inventory(policy, ['test_required.py'], xml)
    with pytest.raises(ValueError, match='missing'):
        guard.verify_inventory(policy, ['test_required.py'], xml.replace(b'test_review', b'test_other'))


def test_dataset_row_lock_is_a_required_mysql_check():
    assert any('test_registration_waits_for_real_dataset_row_lock' in path for path in MYSQL_TESTS)
