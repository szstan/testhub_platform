from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from apps.executions.source_contract import SourceBindingError
from apps.executions.source_workers import _ui_execute
from apps.ui_automation.selenium_engine import SeleniumTestEngine


@pytest.mark.parametrize('engine', ['selenium', 'unexpected'])
def test_unified_worker_rejects_disabled_or_unknown_engine_before_suite_mutation(settings, engine):
    settings.UI_SELENIUM_COMPATIBILITY = False
    suite = Mock(execution_status='not_run')
    actor = SimpleNamespace(is_authenticated=True, is_staff=False, is_superuser=False)
    with patch('apps.ui_automation.test_executor.TestExecutor') as runner:
        with pytest.raises(SourceBindingError):
            _ui_execute(suite, SimpleNamespace(kind='suite'), None, actor, {'engine': engine})
        runner.assert_not_called()
    suite.save.assert_not_called()
    assert suite.execution_status == 'not_run'


def test_explicit_chrome_pair_skips_download_and_sets_browser(settings, tmp_path):
    for name in ('UI_CHROME_BINARY', 'UI_CHROMEDRIVER_PATH'):
        path = tmp_path / name
        path.touch(mode=0o700)
        setattr(settings, name, str(path))
    from apps.ui_automation.selenium_engine import chrome_driver_path
    options = Mock()
    with patch.dict('sys.modules', {'webdriver_manager': None, 'webdriver_manager.chrome': None}):
        assert SeleniumTestEngine.check_execution_environment('chrome') == (True, None)
        assert chrome_driver_path(options) == settings.UI_CHROMEDRIVER_PATH
        assert options.binary_location == settings.UI_CHROME_BINARY


@pytest.mark.parametrize('browser,driver', [('relative-path', ''), ('', 'relative-path'), ('missing', 'missing')])
def test_unusable_chrome_pair_fails_closed_without_cache_or_download(settings, browser, driver):
    settings.UI_CHROME_BINARY = browser
    settings.UI_CHROMEDRIVER_PATH = driver
    with patch.dict('sys.modules', {'webdriver_manager': None, 'webdriver_manager.chrome': None}):
        ready, reason = SeleniumTestEngine.check_execution_environment('chrome')
        assert not ready and 'UI_CHROME' in reason
