import pytest
from rest_framework.test import APIClient

from apps.api_testing.contracts import materialized_contract_case_ref
from apps.api_testing.models import OpenApiContractSpec
from apps.projects.models import Project
from apps.testcases.models import TestCase as Case
from apps.users.models import User


@pytest.mark.django_db
def test_contract_diff_only_links_materialized_cases_in_this_project_and_spec():
    owner = User.objects.create_user(username='contract-impact-owner')
    project = Project.objects.create(name='Impact', owner=owner)
    other = Project.objects.create(name='Other', owner=owner)
    old = OpenApiContractSpec.objects.create(project=project, name='Shop', version='1', document={
        'paths': {'/checkout': {'post': {'operationId': 'checkout', 'responses': {'200': {}}}}},
    })
    new = OpenApiContractSpec.objects.create(project=project, name='Shop', version='2', document={'paths': {}})
    ref = materialized_contract_case_ref(old, 'checkout', 'positive')
    linked = Case.objects.create(project=project, author=owner, title='Linked', external_ref=ref)
    Case.objects.create(project=other, author=owner, title='Different project', external_ref=ref)
    Case.objects.create(project=project, author=owner, title='Ambiguous', external_ref='openapi:checkout:positive')
    client = APIClient()
    client.force_authenticate(owner)
    path = f'/api/api-testing/openapi-contracts/{new.pk}/diff/'
    response = client.post(path, {'baseline_id': old.pk}, format='json')
    assert response.status_code == 200 and not response.data['passed']
    assert response.data['impact']['cases'] == [
        {'id': linked.pk, 'spec_id': old.pk, 'operation': 'checkout', 'change': 'removed', 'kind': 'positive'},
    ]
    assert client.post(path, {'baseline_id': 'invalid'}, format='json').status_code == 400
