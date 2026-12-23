"""Regressions from local JMeter 5.6.3 and Locust 2.46.3 process checks."""
import ast
import json
import sys
from unittest.mock import Mock
from xml.etree import ElementTree as ET

import pytest

from apps.perf_testing.engines.base import EngineError
from apps.perf_testing.engines.jmeter_engine import JmeterEngine
from apps.perf_testing.engines.jmx_builder import build_jmx
from apps.perf_testing.engines.locust_engine import LOCUSTFILE_TEMPLATE, LocustEngine


@pytest.mark.parametrize('url,host,port,path', [
    ('https://example.org:8443/item;a=1?q=2#not-sent', 'example.org', '8443', '/item;a=1?q=2'),
    ('https://example.org/', 'example.org', '', '/'),
    ('http://[::1]:8100/foo', '::1', '8100', '/foo'),
    ('/item?n=1', '127.0.0.1', '8090', '/api/item?n=1'),
    ('//other.invalid/item', '127.0.0.1', '8090', '/api/other.invalid/item'),
])
def test_jmeter_sampler_matches_preflight_origin(tmp_path, url, host, port, path):
    engine = JmeterEngine({
        'env_config': {'base_url': 'http://127.0.0.1:8090/api/'},
        'steps': [{'url': url}], 'load_config': {'concurrency': 1, 'duration': 3},
    }, work_dir=str(tmp_path), jmeter_bin=[sys.executable])
    engine.prepare()
    sampler = ET.parse(engine.jmx_path).find('.//HTTPSamplerProxy')
    properties = {el.get('name'): el.text or '' for el in sampler}
    assert properties['HTTPSampler.domain'] == host
    assert properties['HTTPSampler.port'] == port
    assert properties['HTTPSampler.path'] == path


@pytest.mark.parametrize('url', ['http://127.0.0.1:0/', 'http://localhost:70000/', 'http://user@localhost/'])
def test_invalid_jmeter_authority_is_not_silently_retargeted(url):
    with pytest.raises(ValueError):
        build_jmx({'steps': [{'url': url}]})


def test_locust_generated_input_is_data_even_with_embedded_quotes():
    value = {'steps': [{'name': "the ''' marker", 'body': 'line 1\nline 2'}]}
    module = ast.parse(LOCUSTFILE_TEMPLATE.format(scenario_json=json.dumps(value)))
    assignment = next(node for node in module.body if isinstance(node, ast.Assign))
    assert json.loads(ast.literal_eval(assignment.value.args[0])) == value


def test_locust_prefers_completed_counts_over_periodic_csv(tmp_path):
    engine = LocustEngine({}, work_dir=str(tmp_path))
    header = 'Type,Name,Request Count,Failure Count\n'
    (tmp_path / 'locust_stats.csv').write_text(header + ',Aggregated,15,0\n')
    (tmp_path / 'locust_final.csv.tmp').write_text(header + ',Aggregated,17,0\n')
    assert engine.collect()['summary']['total_requests'] == 15
    (tmp_path / 'locust_final.csv').write_text(header + ',Aggregated,18,1\n')
    engine.process = Mock(returncode=1)
    summary = engine.collect()['summary']
    assert (summary['total_requests'], summary['failed_requests']) == (18, 1)


@pytest.mark.parametrize('code,count', [(0, 0), (1, 18)])
def test_locust_rejects_missing_samples_and_abnormal_exit(tmp_path, code, count):
    engine = LocustEngine({}, work_dir=str(tmp_path))
    engine.process = Mock(returncode=code)
    (tmp_path / 'locust_stats.csv').write_text(
        f'Type,Name,Request Count,Failure Count\n,Aggregated,{count},0\n'
    )
    with pytest.raises(EngineError):
        engine.collect()


@pytest.mark.parametrize('engine_type,attr', [(LocustEngine, 'process'), (JmeterEngine, '_proc')])
def test_force_stop_uses_portable_process_kill(tmp_path, engine_type, attr):
    engine = engine_type({}, work_dir=str(tmp_path))
    proc = Mock()
    proc.poll.return_value = None
    setattr(engine, attr, proc)
    engine.stop(graceful=False)
    proc.kill.assert_called_once_with()
    assert engine._stopping


def test_jmeter_process_without_samples_is_not_success(tmp_path):
    engine = JmeterEngine({'steps': [{'url': 'http://127.0.0.1/'}]},
                          work_dir=str(tmp_path), jmeter_bin=[sys.executable, '-c', 'pass'])
    engine._sample_interval = 0.05
    with pytest.raises(EngineError, match='JMeter'):
        engine.run()
