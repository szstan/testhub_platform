from unittest.mock import AsyncMock, patch

import pytest
from asgiref.sync import async_to_sync

from apps.requirement_analysis.services import AIService


def test_analysis_provider_failure_propagates_without_sample_fallback():
    failure = RuntimeError('provider unavailable')
    with patch(
        'apps.requirement_analysis.advanced_analyzer.advanced_analyzer.analyze_requirements_advanced',
        new_callable=AsyncMock,
        side_effect=failure,
    ), patch.object(
        AIService,
        '_fallback_analyze_requirements',
        new_callable=AsyncMock,
    ) as fallback:
        with pytest.raises(RuntimeError, match='provider unavailable'):
            async_to_sync(AIService.analyze_requirements)('real input', 'requirements')

    fallback.assert_not_awaited()
