"""The protected CI parent assigns a separate writable tree to each candidate."""
from copy import deepcopy
from pathlib import Path
import runpy

import pytest

from backend import settings as base


def test_ci_worker_paths_do_not_write_to_checkout(tmp_path, monkeypatch):
    original = deepcopy(base.LOGGING)
    monkeypatch.setenv('TESTHUB_CI_SCRATCH', str(tmp_path))
    candidate = runpy.run_path(str(Path(base.BASE_DIR) / 'backend' / 'test_settings.py'))
    assert base.LOGGING == original
    files = {Path(handler['filename']) for handler in candidate['LOGGING']['handlers'].values()
             if 'filename' in handler}
    assert files == {tmp_path / 'logs' / 'app.log', tmp_path / 'logs' / 'error.log'}
    assert candidate['MEDIA_ROOT'] == tmp_path / 'media'
    assert candidate['JUDGE_KB_DIR'].is_relative_to(tmp_path)
    assert Path(candidate['DATABASES']['default']['NAME']).parent == tmp_path


def test_ci_worker_rejects_relative_scratch(monkeypatch):
    monkeypatch.setenv('TESTHUB_CI_SCRATCH', 'relative')
    with pytest.raises(ValueError, match='existing absolute directory'):
        runpy.run_path(str(Path(base.BASE_DIR) / 'backend' / 'test_settings.py'))
