"""A candidate cannot replace the installed pytest bootstrap with pytest.py."""
import os
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

from scripts.ci_pr_guard import candidate_pytest_command


def test_candidate_pytest_module_does_not_replace_trusted_runner(tmp_path):
    (tmp_path / 'pytest.py').write_text('raise AssertionError("candidate pytest bootstrap ran")\n')
    (tmp_path / 'test_required.py').write_text('def test_required_case():\n    assert True\n')
    (tmp_path / 'pytest.ini').write_text('[pytest]\n')
    report = tmp_path / 'junit.xml'
    env = {k: v for k, v in os.environ.items() if k.upper() in
           {'PATH', 'SYSTEMROOT', 'WINDIR', 'TMP', 'TEMP', 'PATHEXT'}}
    env.update(PYTHONPATH=str(tmp_path), PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTHONDONTWRITEBYTECODE='1')
    command = candidate_pytest_command(['-c', str(tmp_path / 'pytest.ini'), 'test_required.py'], report)
    result = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, timeout=25)
    assert result.returncode == 0, result.stdout.decode(errors='replace')[-800:]
    tests = list(ET.parse(report).iter('testcase'))
    assert len(tests) == 1 and tests[0].get('name') == 'test_required_case'
    assert tests[0].find('failure') is None
