"""XLSX export must not silently truncate judge record evidence."""

from io import BytesIO
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from openpyxl import load_workbook
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.llm_judge.models import JudgeRecord, Rubric
from apps.llm_judge.views import JudgeRecordViewSet

MAX_XLSX_CELL_CHARS = 32767


def _view_response(user, action, path, **view_kwargs):
    request = APIRequestFactory().get(path)
    force_authenticate(request, user=user)
    return JudgeRecordViewSet.as_view({'get': action})(request, **view_kwargs)


def _record(user, request_id, *, question='Question', answer='Answer'):
    rubric = Rubric.objects.get_or_create(name='R2 export fidelity rubric')[0]
    return JudgeRecord.objects.create(
        request_id=request_id,
        rubric=rubric,
        question=question,
        answer=answer,
        created_by=user,
    )


@pytest.mark.django_db
def test_export_rejects_oversized_answer_before_creating_workbook():
    user = get_user_model().objects.create_user(username='r2-export-oversized-answer')
    record = _record(user, 'r2-export-too-long', answer='x' * (MAX_XLSX_CELL_CHARS + 1))

    with patch('openpyxl.Workbook') as workbook:
        response = _view_response(user, 'export', '/api/llm-judge/records/export/')

    assert response.status_code == 400
    assert response.data['record_id'] == record.pk
    assert response.data['field'] == 'answer'
    assert response.data['limit'] == MAX_XLSX_CELL_CHARS
    assert '超过' in response.data['error']
    workbook.assert_not_called()


@pytest.mark.django_db
def test_export_preserves_maximum_length_formula_literal_and_full_record_detail():
    user = get_user_model().objects.create_user(username='r2-export-exact-limit')
    answer = 'x' * MAX_XLSX_CELL_CHARS
    record = _record(user, 'r2-export-exact-limit', question='=2+2', answer=answer)

    response = _view_response(user, 'export', '/api/llm-judge/records/export/')

    assert response.status_code == 200
    workbook = load_workbook(BytesIO(response.content), read_only=True, data_only=False)
    worksheet = workbook.active
    assert worksheet['C2'].value == '=2+2'
    assert worksheet['C2'].data_type == 's'
    assert worksheet['D2'].value == answer
    assert len(worksheet['D2'].value) == MAX_XLSX_CELL_CHARS
    workbook.close()

    detail = _view_response(
        user, 'retrieve', f'/api/llm-judge/records/{record.pk}/', pk=record.pk,
    )
    assert detail.status_code == 200, detail.data
    assert detail.data['answer'] == answer
