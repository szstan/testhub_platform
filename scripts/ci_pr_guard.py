#!/usr/bin/env python3
"""Hosted Linux PR/MR driver. Run ONLY from an independently protected checkout.

The validator, test selection, templates and process status stay in the parent.
The candidate is code under test, never the interpreter of the merge policy.
"""
import argparse
import ast
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

if __package__:
    from . import ci_quality_loop as loop
else:
    # python -I ignores the caller's cwd and PYTHONPATH.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import ci_quality_loop as loop

POLICY = Path(__file__).resolve().parents[1]
MAX_XML = 20 * 1024 * 1024


def candidate_env(home):
    # Do not forward CI variables, including custom project/group variables,
    # command files, runner tokens or proxy credentials, to candidate code.
    return {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': str(home), 'TMPDIR': str(home),
            'TESTHUB_CI_SCRATCH': str(home),
            'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONUTF8': '1', 'ANALYTICS_ENABLED': 'true',
            'APP_ENV': 'testing', 'DJANGO_SETTINGS_MODULE': 'backend.test_settings'}


def stage_tree(candidate, policy, dest, tests):
    """Copy only tracked regular files. Install the base's required tests and config."""
    paths = subprocess.check_output(['git', '-C', str(candidate), 'ls-files', '-z']).split(b'\0')
    for entry in paths:
        if not entry:
            continue
        rel = Path(os.fsdecode(entry))
        source = candidate / rel
        if rel.is_absolute() or '..' in rel.parts or source.resolve() != source or not source.is_file():
            raise ValueError('Unsupported checkout entry')
        if rel.name in {'conftest.py', 'pytest.ini'} or rel.as_posix() in tests:
            continue
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    for rel in ['pytest.ini', *tests, *(str(p.relative_to(policy)) for p in policy.rglob('conftest.py'))]:
        source = policy / rel
        if not source.is_file() or not source.resolve().is_relative_to(policy):
            raise ValueError('Missing protected policy file')
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)


def verify_inventory(policy, tests, report):
    """Even a successful run must contain every required named test, not just N rows."""
    actual = {(case.get('classname', '').split('.')[-1], case.get('name', '').split('[', 1)[0])
              for case in ET.fromstring(report).iter('testcase')}
    for path in tests:
        source = policy / path
        tree = ast.parse(source.read_text(encoding='utf-8-sig'))
        expected = set()
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith('test_'):
                expected.add((source.stem, node.name))
            if isinstance(node, ast.ClassDef):
                expected.update((node.name, m.name) for m in node.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name.startswith('test_'))
        if not expected or not expected.issubset(actual):
            raise ValueError('Required base test missing from candidate report')


def candidate_pytest_command(tests, report):
    # Bootstrap pytest from the trusted interpreter, never from a candidate's
    # cwd or PYTHONPATH. pytest may then add the staged project for collection.
    return [sys.executable, '-I', '-m', 'pytest', '-p', 'no:cacheprovider', '-q',
            *tests, f'--junitxml={report}']


def run_candidate(candidate, tests, report_path, timeout):
    if sys.platform != 'linux' or os.geteuid() != 0 or not Path('/usr/bin/setpriv').is_file():
        raise ValueError('A disposable Linux container with privilege separation is required')
    with tempfile.TemporaryDirectory(prefix='testhub-pr-', dir='/tmp') as workspace:
        root = Path(workspace)
        root.chmod(0o755)
        source = root / 'src'
        scratch = root / 'scratch'
        scratch.mkdir(mode=0o700)
        os.chown(scratch, 65534, 65534)
        stage_tree(candidate, POLICY, source, tests)
        xml = scratch / 'junit.xml'
        cmd = ['/usr/bin/setpriv', '--reuid=65534', '--regid=65534', '--clear-groups', '--no-new-privs',
               *candidate_pytest_command(tests, xml)]
        process = subprocess.Popen(cmd, cwd=source, env=candidate_env(scratch), start_new_session=True,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            loop._terminate_process(process)
            raise
        # Copy a bounded regular file, never follow a link supplied by the test process.
        with os.fdopen(os.open(xml, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 65534:
                raise ValueError('Invalid candidate evidence')
            raw = stream.read(MAX_XML + 1)
        if len(raw) > MAX_XML:
            raise ValueError('Candidate evidence exceeds size limit')
        report_path.write_bytes(raw)
        if code == 0:
            try:
                verify_inventory(POLICY, tests, raw)
            except (ET.ParseError, ValueError):
                print('Required test inventory not proven', file=sys.stderr)
                return 2
        return code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('platform', 'candidate', 'repository', 'run-id', 'attempt', 'sha', 'results-dir', 'summary-file'):
        parser.add_argument('--' + key, required=True)
    parser.add_argument('--template', default='')
    args = parser.parse_args()
    candidate = Path(args.candidate).resolve()
    if candidate == POLICY or not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})', args.sha):
        parser.error('Expected separate policy and candidate checkouts and a full commit SHA')
    if subprocess.check_output(['git', '-C', str(candidate), 'rev-parse', 'HEAD'], text=True).strip() != args.sha:
        parser.error('Candidate SHA mismatch')
    directory = Path(args.results_dir).resolve()
    if directory.is_relative_to(candidate):
        parser.error('Evidence directory must be outside candidate checkout')
    args.suite, args.shard, args.enabled = 'pr-regression', '0', True
    args.timeout_seconds, args.github_output, args.build_reference = 2100, None, args.sha
    args.report, args.state = str(directory / 'junit.xml'), str(directory / 'run-state.json')
    loop.run_suite(args, isolated_runner=lambda *a: run_candidate(candidate, *a))
    return loop.pr_feedback(args)


if __name__ == '__main__':
    raise SystemExit(main())
