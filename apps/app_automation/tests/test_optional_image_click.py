from unittest.mock import Mock

import pytest

pytest.importorskip('airtest.core.api', reason='Visual runner requires the APP Python dependencies')
from apps.app_automation.runners import ui_flow_runner as flow


@pytest.fixture
def runner(monkeypatch):
    instance = flow.UiFlowRunner.__new__(flow.UiFlowRunner)
    instance.appium_driver = None
    instance._resolve_selector = Mock(return_value=Mock(match_in=Mock()))
    instance._image_lookup_once = Mock(return_value=None)
    instance._visual_mutate = Mock()
    monkeypatch.setattr(flow, 'touch', Mock(side_effect=AssertionError('No real I/O')))
    return instance


def click(runner, **config):
    return runner._dispatch_step({'selector': 'popup-confirm.png', 'selector_type': 'image', **config}, 'click')


def test_optional_image_absence_is_not_an_assertion_or_a_device_call(runner):
    assert click(runner, skip_if_image_absent=True) == {'clicked': False, 'reason': 'image_absent'}
    runner._visual_mutate.assert_not_called()
    assert not getattr(runner, '_assertions_executed', 0)
    with pytest.raises(flow.device_actions.DeviceActionError):
        click(runner)


def test_optional_image_mutates_once_on_a_match(runner):
    runner._image_lookup_once.return_value = (8, 12)
    assert click(runner, skip_if_image_absent=True) == {'clicked': True}
    runner._visual_mutate.assert_called_once_with(flow.touch, (8, 12))


def test_optional_image_does_not_swallow_recognition_or_configuration_errors(runner):
    runner._image_lookup_once.side_effect = flow.device_actions.DeviceActionError('recognition unavailable')
    with pytest.raises(flow.device_actions.DeviceActionError):
        click(runner, skip_if_image_absent=True)
    runner._resolve_selector.return_value = None
    with pytest.raises(ValueError):
        click(runner, skip_if_image_absent=True)
    with pytest.raises(ValueError):
        click(runner, skip_if_image_absent='false')
    with pytest.raises(ValueError):
        click(runner, skip_if_image_absent=True, selector_type='pos')
    runner._visual_mutate.assert_not_called()
