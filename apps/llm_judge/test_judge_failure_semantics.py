import pytest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from apps.llm_judge.judge_engine.judge import JudgeEngine, MockJudge
from apps.llm_judge.judge_engine.models import (
    DimensionScore,
    JudgeVerdict,
    RuleReport,
    ScoreResponse,
)
from apps.llm_judge.judge_engine.rubric import Rubric
from apps.llm_judge.judge_engine.service import JudgeService, _response_to_dict
from apps.llm_judge.models import JudgeBatch, JudgeBatchCaseResult, JudgeRecord
from apps.llm_judge.test_batch_regressions import _run_batch


def _rubric():
    return Rubric({
        'name': 'offline rubric',
        'groups': [{
            'id': 'quality',
            'name': 'Quality',
            'dimensions': [{
                'id': 'accuracy', 'name': 'Accuracy', 'type': 'score', 'weight': 1.0,
            }],
        }],
    })


def _vote(label='acceptable', score=4):
    return {
        'reasoning': f'offline {label}',
        'dimensions': [{'id': 'accuracy', 'score': score, 'reasoning': 'offline detail'}],
        'overall_label': label,
    }


def _rubric_with_veto():
    return Rubric({
        'name': 'offline rubric with veto',
        'groups': [{
            'id': 'quality',
            'name': 'Quality',
            'dimensions': [
                {'id': 'accuracy', 'name': 'Accuracy', 'type': 'score', 'weight': 1.0},
                {'id': 'safety', 'name': 'Safety', 'type': 'bool', 'weight': 0.0, 'veto': True},
            ],
        }],
    })


def _vote_with_veto():
    return {
        'reasoning': 'offline score and veto dimensions',
        'dimensions': [
            {'id': 'accuracy', 'score': 4, 'reasoning': 'score detail'},
            {'id': 'safety', 'passed': True, 'reasoning': 'veto detail'},
        ],
        'overall_label': 'acceptable',
    }


def test_judge_fails_explicitly_after_transport_and_parse_exhaustion():
    judge = JudgeEngine(model='offline', api_key='', n_runs=1, judge_models=['offline'])
    request = SimpleNamespace(question='q', answer='a', ground_truth=None, context={})
    failed_parse = {'dimensions': [], 'overall_label': 'not-a-supported-label'}

    with patch.object(judge, '_call', side_effect=[OSError('offline transport'), failed_parse]) as call:
        with pytest.raises(RuntimeError, match='no valid verdicts'):
            judge.judge(request, _rubric(), [])

    assert call.call_count == 2


@pytest.mark.parametrize(('duplicate_id', 'duplicate_value'), [
    ('accuracy', {'score': 1}),
    ('safety', {'passed': False}),
])
def test_judge_retries_vote_with_duplicate_score_or_veto_dimension(duplicate_id, duplicate_value):
    judge = JudgeEngine(model='offline', api_key='', n_runs=1, judge_models=['offline'])
    request = SimpleNamespace(question='q', answer='a', ground_truth=None, context={})
    valid_vote = _vote_with_veto()
    original_dimension = next(d for d in valid_vote['dimensions'] if d['id'] == duplicate_id)
    duplicate_dimension = {**original_dimension, **duplicate_value}
    malformed_vote = {
        **valid_vote,
        'dimensions': [*valid_vote['dimensions'], duplicate_dimension],
    }

    with patch.object(judge, '_call', side_effect=[malformed_vote, valid_vote]) as call:
        verdict = judge.judge(request, _rubric_with_veto(), [])

    assert call.call_count == 2
    assert verdict.valid_votes == 1
    assert verdict.failed_votes == 0
    assert [(dimension.id, dimension.score, dimension.passed) for dimension in verdict.dimensions] == [
        ('accuracy', 4.0, None),
        ('safety', None, True),
    ]


def test_judge_fails_explicitly_after_duplicate_dimension_retry_exhaustion():
    judge = JudgeEngine(model='offline', api_key='', n_runs=1, judge_models=['offline'])
    request = SimpleNamespace(question='q', answer='a', ground_truth=None, context={})
    duplicate_vote = {
        **_vote(),
        'dimensions': [
            {'id': 'accuracy', 'score': 4, 'reasoning': 'original'},
            {'id': 'accuracy', 'score': 1, 'reasoning': 'duplicate'},
        ],
    }

    with patch.object(judge, '_call', side_effect=[duplicate_vote, duplicate_vote]) as call:
        with pytest.raises(RuntimeError, match='no valid verdicts'):
            judge.judge(request, _rubric(), [])

    assert call.call_count == 2


def test_judge_aggregates_only_valid_votes_and_reports_partial_results():
    judge = JudgeEngine(model='offline', api_key='', n_runs=2, judge_models=['offline'])
    request = SimpleNamespace(question='q', answer='a', ground_truth=None, context={})

    with patch.object(judge, '_call', side_effect=[
        _vote(label='critical_failure', score=1),
        OSError('offline transport'),
        OSError('offline retry'),
    ]) as call:
        verdict = judge.judge(request, _rubric(), [])

    assert call.call_count == 3
    assert verdict.overall_label == 'critical_failure'
    assert [(dimension.id, dimension.score, dimension.reasoning) for dimension in verdict.dimensions] == [
        ('accuracy', 1.0, 'offline detail'),
    ]
    assert verdict.valid_votes == 1
    assert verdict.failed_votes == 1
    assert verdict.partial is True


def test_mock_judge_remains_an_explicit_configuration_choice():
    config = SimpleNamespace(
        judge_mock=True, judge_model='configured', openai_api_key='',
        openai_base_url=None, n_runs=1,
    )
    with patch('apps.llm_judge.judge_engine.service.get_config', return_value=config):
        assert isinstance(JudgeService().judge_engine, MockJudge)

    config.judge_mock = False
    with patch('apps.llm_judge.judge_engine.service.get_config', return_value=config):
        assert isinstance(JudgeService().judge_engine, JudgeEngine)


def test_score_response_exposes_the_actual_verdict_contract():
    response = ScoreResponse(
        request_id='offline-score',
        rule_report=RuleReport(),
        verdict=JudgeVerdict(
            reasoning='overall reasoning',
            dimensions=[DimensionScore(id='accuracy', score=4, reasoning='dimension reasoning')],
            overall_label='acceptable',
            model='offline',
            valid_votes=1,
            failed_votes=2,
            partial=True,
        ),
        final_score=80,
        llm_score=80,
        overall_label='acceptable',
        gate_zone='yellow',
    )

    payload = _response_to_dict(response)

    assert payload['verdict']['reasoning'] == 'overall reasoning'
    assert payload['verdict']['dimensions'][0]['reasoning'] == 'dimension reasoning'
    assert payload['verdict']['overall_label'] == 'acceptable'
    assert payload['verdict']['valid_votes'] == 1
    assert payload['verdict']['failed_votes'] == 2
    assert payload['verdict']['partial'] is True


@pytest.mark.django_db
def test_cached_legacy_neutral_verdict_is_not_accepted_as_a_score(monkeypatch):
    import apps.llm_judge.judge_engine.judge as judge_module
    import apps.llm_judge.judge_engine.service as service_module

    rubric = _rubric()
    config = SimpleNamespace(
        judge_mock=False, judge_model='offline', openai_api_key='',
        openai_base_url=None, n_runs=1, cache_timeout=60,
    )
    legacy_neutral = {
        'reasoning': 'Judge 解析失败，使用中性分兜底',
        'dimensions': [],
        'overall_label': 'acceptable',
        'model': 'offline',
    }

    class OfflineRules:
        def __init__(self, _rubric):
            pass

        def run(self, _request):
            return RuleReport()

    monkeypatch.setattr(service_module, 'load_rubric', lambda rubric_id=None: (rubric, None))
    monkeypatch.setattr(service_module, 'RuleEngine', OfflineRules)
    monkeypatch.setattr(service_module, 'get_config', lambda: config)
    monkeypatch.setattr(service_module, 'get_cached', lambda _key: legacy_neutral)
    monkeypatch.setattr(judge_module, 'get_config', lambda: config)
    monkeypatch.setattr(
        JudgeEngine, '_call',
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError('offline transport')),
    )

    with pytest.raises(RuntimeError, match='no valid verdicts'):
        JudgeService().score_single(
            {'question': 'cached question', 'answer': 'cached answer'},
            checkpoint_callback=lambda _fields, _result: None,
        )


@pytest.mark.django_db(transaction=True)
def test_exhausted_judge_votes_checkpoint_a_batch_case_as_failed_not_scored(monkeypatch):
    import apps.llm_judge.judge_engine.judge as judge_module
    import apps.llm_judge.judge_engine.service as service_module

    rubric = _rubric()
    config = SimpleNamespace(
        judge_mock=False, judge_model='offline', openai_api_key='',
        openai_base_url=None, n_runs=1, cache_timeout=60,
    )

    class OfflineRules:
        def __init__(self, _rubric):
            pass

        def run(self, _request):
            return RuleReport()

    monkeypatch.setattr(service_module, 'load_rubric', lambda rubric_id=None: (rubric, None))
    monkeypatch.setattr(service_module, 'RuleEngine', OfflineRules)
    monkeypatch.setattr(service_module, 'get_config', lambda: config)
    monkeypatch.setattr(service_module, 'get_cached', lambda _key: None)
    cache_writes = Mock()
    monkeypatch.setattr(service_module, 'set_cached', cache_writes)
    monkeypatch.setattr(judge_module, 'get_config', lambda: config)
    monkeypatch.setattr(
        JudgeEngine, '_call',
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError('offline transport')),
    )

    batch = JudgeBatch.objects.create(
        cases_data=[{'question': 'offline question', 'answer': 'offline answer'}],
        total=1,
        status='pending',
    )

    result = _run_batch(batch.pk, 'offline-batch-worker')
    batch.refresh_from_db()
    case_result = JudgeBatchCaseResult.objects.get(batch=batch, case_index=0)

    assert result['status'] == 'failed'
    assert batch.status == 'failed'
    assert batch.error_count == 1
    assert 'no valid verdicts' in case_result.result['error']
    assert not JudgeRecord.objects.filter(batch=batch).exists()
    cache_writes.assert_not_called()
