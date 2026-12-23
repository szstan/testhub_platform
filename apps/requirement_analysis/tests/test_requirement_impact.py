import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.projects.models import Project, ProjectMember
from apps.requirement_analysis.models import (
    BusinessRequirement,
    GeneratedTestCase,
    RequirementAnalysis,
    RequirementDocument,
    RequirementImpactDraft,
)
from apps.testcases.models import TestCase as SavedTestCase
from apps.users.models import User


pytestmark = pytest.mark.django_db


def make_user(username):
    return User.objects.create_user(username=username, password='StrongPass123')


def make_document(project, owner, title, text):
    return RequirementDocument.objects.create(
        title=title,
        file=SimpleUploadedFile(f'{title}.txt', text.encode('utf-8'), content_type='text/plain'),
        document_type='txt',
        status='analyzed',
        uploaded_by=owner,
        project=project,
        extracted_text=text,
    )


def client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def test_impact_compare_separates_explicit_links_from_heuristic_candidates_and_is_read_only():
    owner = make_user('impact-owner')
    project = Project.objects.create(name='Impact project', owner=owner)
    before = make_document(project, owner, 'Before', '用户使用密码登录。\n')
    after = make_document(
        project, owner, 'After', '用户使用密码登录。\n用户可使用短信验证码登录，验证码有效期上限为 5 分钟。\n',
    )
    analysis = RequirementAnalysis.objects.create(document=after, requirements_count=1)
    requirement = BusinessRequirement.objects.create(
        analysis=analysis,
        requirement_id='REQ-LOGIN-2',
        requirement_name='短信验证码登录',
        requirement_type='functional',
        module='登录',
        requirement_level='high',
        description='用户可使用短信验证码登录，验证码 5 分钟有效。',
        acceptance_criteria='验证码 5 分钟有效。',
    )
    GeneratedTestCase.objects.create(
        requirement=requirement,
        case_id='AI-LOGIN-1',
        title='验证码有效期边界',
        priority='P1',
        precondition='验证码已发送',
        test_steps='等待验证码失效',
        expected_result='过期验证码不可登录',
    )
    project_case = SavedTestCase.objects.create(
        project=project,
        title='短信验证码登录边界测试',
        description='验证验证码有效期与过期行为',
        preconditions='用户已进入登录页',
        steps='输入短信验证码并提交',
        expected_result='有效期内可登录，过期后拒绝登录',
        author=owner,
    )
    other_project = Project.objects.create(name='Other impact project', owner=owner)
    SavedTestCase.objects.create(
        project=other_project,
        title='验证码登录',
        expected_result='登录结果',
        author=owner,
    )

    from apps.executions.models import ExecutionJob, ExecutionRequirementLink, RequirementTestCaseLink
    RequirementTestCaseLink.objects.create(requirement=requirement, test_case=project_case)
    job = ExecutionJob.objects.create(project=project, source_type='api', source_id='linked', requested_by=owner)
    foreign = ExecutionJob.objects.create(project=other_project, source_type='api', source_id='other', requested_by=owner)
    for execution in (job, foreign):
        ExecutionRequirementLink.objects.create(requirement=requirement, job=execution)
    client = client_for(owner)
    response = client.post('/api/requirement-analysis/impact/compare/', {
        'project_id': project.pk,
        'before_document_id': before.pk,
        'after_document_id': after.pk,
    }, format='json')

    assert response.status_code == 200
    payload = response.json()
    assert [row['id'] for row in payload['manual_links']['items']] == [project_case.pk]
    assert [row['id'] for row in payload['execution_links']['items']] == [job.pk]
    assert payload['difference']['added_count'] == 1
    assert payload['difference']['added'][0] == '用户可使用短信验证码登录，验证码有效期上限为 5 分钟。'
    assert [item['case_id'] for item in payload['explicitly_linked_cases']['items']] == ['AI-LOGIN-1']
    assert payload['explicitly_linked_cases']['items'][0]['requirement_id'] == 'REQ-LOGIN-2'
    assert [item['id'] for item in payload['candidate_cases']['items']] == [project_case.pk]
    assert payload['candidate_cases']['items'][0]['classification'] == 'heuristic_candidate'
    assert payload['suggestions'][0]['kind'] == 'boundary'
    assert payload['review_draft']['status'] == 'needs_human_review'
    assert payload['review_draft']['automatic_asset_changes'] is False
    assert SavedTestCase.objects.filter(project=project).count() == 1
    assert GeneratedTestCase.objects.count() == 1

    saved_draft = client.post('/api/requirement-analysis/impact/drafts/create/', {
        'project_id': project.pk,
        'before_document_id': before.pk,
        'after_document_id': after.pk,
    }, format='json')
    assert saved_draft.status_code == 201
    stored_evidence = RequirementImpactDraft.objects.get(pk=saved_draft.data['id']).evidence
    assert saved_draft.data['manual_links'] == payload['manual_links']
    assert saved_draft.data['execution_links'] == payload['execution_links']
    assert stored_evidence['difference'] == payload['difference']
    assert stored_evidence['explicitly_linked_cases'] == payload['explicitly_linked_cases']
    assert stored_evidence['candidate_cases'] == payload['candidate_cases']
    assert stored_evidence['suggestions'] == payload['suggestions']


def test_impact_sources_and_compare_are_limited_to_same_visible_project():
    owner = make_user('impact-scope-owner')
    member = make_user('impact-scope-member')
    outsider = make_user('impact-scope-outsider')
    project = Project.objects.create(name='Visible project', owner=owner)
    ProjectMember.objects.create(project=project, user=member, role='viewer')
    first = make_document(project, owner, 'Visible old', 'Old text')
    second = make_document(project, owner, 'Visible new', 'New text')
    private_project = Project.objects.create(name='Private project', owner=owner)
    private_document = make_document(private_project, owner, 'Private', 'Private text')
    member_client = client_for(member)
    outsider_client = client_for(outsider)

    sources = member_client.get('/api/requirement-analysis/impact/sources/', {'project_id': project.pk})
    denied_sources = outsider_client.get('/api/requirement-analysis/impact/sources/', {'project_id': project.pk})
    wrong_project = member_client.post('/api/requirement-analysis/impact/compare/', {
        'project_id': project.pk,
        'before_document_id': first.pk,
        'after_document_id': private_document.pk,
    }, format='json')

    assert sources.status_code == 200
    assert [document['id'] for document in sources.json()['documents']] == [second.pk, first.pk]
    assert denied_sources.status_code == 404
    assert wrong_project.status_code == 404
    assert member_client.post('/api/requirement-analysis/impact/compare/', {
        'project_id': project.pk,
        'before_document_id': first.pk,
        'after_document_id': second.pk,
    }, format='json').status_code == 200


def test_impact_draft_requires_project_write_and_independent_approver_and_rejects_stale_or_duplicate_decisions():
    approver = make_user('impact-review-owner')
    creator = make_user('impact-review-creator')
    viewer = make_user('impact-review-viewer')
    project = Project.objects.create(name='Impact review project', owner=approver)
    ProjectMember.objects.create(project=project, user=creator, role='tester')
    ProjectMember.objects.create(project=project, user=viewer, role='viewer')
    before = make_document(project, creator, 'Review before', 'Login requires a password.\n')
    after = make_document(project, creator, 'Review after', 'Login requires a password.\nPassword expires after 90 days.\n')
    payload = {
        'project_id': project.pk,
        'before_document_id': before.pk,
        'after_document_id': after.pk,
        'review_draft': {'automatic_asset_changes': True, 'summary': 'client text must not be stored'},
    }
    creator_client = client_for(creator)
    viewer_client = client_for(viewer)
    approver_client = client_for(approver)

    denied_create = viewer_client.post('/api/requirement-analysis/impact/drafts/create/', payload, format='json')
    created = creator_client.post('/api/requirement-analysis/impact/drafts/create/', payload, format='json')

    assert denied_create.status_code == 403
    assert created.status_code == 201
    draft_id = created.json()['id']
    assert created.json()['review_draft']['automatic_asset_changes'] is False
    assert created.json()['review_draft']['summary'] != 'client text must not be stored'
    assert creator_client.post(
        f'/api/requirement-analysis/impact/drafts/{draft_id}/decision/',
        {'decision': 'approved', 'reason': 'self approval'}, format='json',
    ).status_code == 403
    assert viewer_client.post(
        f'/api/requirement-analysis/impact/drafts/{draft_id}/decision/',
        {'decision': 'approved', 'reason': 'viewer cannot approve'}, format='json',
    ).status_code == 403

    before.extracted_text = 'Changed after the draft was created.\n'
    before.save(update_fields=['extracted_text', 'updated_at'])
    stale = approver_client.post(
        f'/api/requirement-analysis/impact/drafts/{draft_id}/decision/',
        {'decision': 'approved', 'reason': 'Approve old recommendation'}, format='json',
    )
    assert stale.status_code == 409
    assert stale.json()['code'] == 'stale_source_documents'
    assert RequirementImpactDraft.objects.get(pk=draft_id).status == 'pending'

    fresh = creator_client.post('/api/requirement-analysis/impact/drafts/create/', {
        **payload,
        'review_draft': {'summary': 'forged'},
    }, format='json')
    approved = approver_client.post(
        f"/api/requirement-analysis/impact/drafts/{fresh.json()['id']}/decision/",
        {'decision': 'approved', 'reason': 'Reviewed the stored change evidence.'}, format='json',
    )
    duplicate = approver_client.post(
        f"/api/requirement-analysis/impact/drafts/{fresh.json()['id']}/decision/",
        {'decision': 'approved', 'reason': 'Repeated approval.'}, format='json',
    )

    assert fresh.status_code == 201
    assert approved.status_code == 200
    assert approved.json()['status'] == 'approved'
    assert approved.json()['decided_by'] == approver.username
    assert approved.json()['decision_reason'] == 'Reviewed the stored change evidence.'
    assert duplicate.status_code == 409
    assert SavedTestCase.objects.filter(project=project).count() == 0
    assert GeneratedTestCase.objects.count() == 0

    rejected_draft = creator_client.post('/api/requirement-analysis/impact/drafts/create/', payload, format='json')
    rejected = approver_client.post(
        f"/api/requirement-analysis/impact/drafts/{rejected_draft.json()['id']}/decision/",
        {'decision': 'rejected', 'reason': 'The suggested scope is too broad.'}, format='json',
    )
    assert rejected.status_code == 200
    assert rejected.json()['status'] == 'rejected'
    assert rejected.json()['decision_reason'] == 'The suggested scope is too broad.'


@pytest.mark.parametrize('which_document', ['before', 'after'])
def test_impact_draft_approval_rejects_title_changes(which_document):
    approver = make_user(f'impact-title-approver-{which_document}')
    creator = make_user(f'impact-title-creator-{which_document}')
    project = Project.objects.create(name=f'Impact title project {which_document}', owner=approver)
    ProjectMember.objects.create(project=project, user=creator, role='tester')
    before = make_document(project, creator, 'Title before', 'The first requirement.\n')
    after = make_document(project, creator, 'Title after', 'The second requirement.\n')
    created = client_for(creator).post('/api/requirement-analysis/impact/drafts/create/', {
        'project_id': project.pk,
        'before_document_id': before.pk,
        'after_document_id': after.pk,
    }, format='json')
    assert created.status_code == 201

    document = before if which_document == 'before' else after
    document.title = f'Renamed {which_document}'
    document.save(update_fields=['title'])
    decision = client_for(approver).post(
        f"/api/requirement-analysis/impact/drafts/{created.data['id']}/decision/",
        {'decision': 'approved', 'reason': 'Review saved evidence'}, format='json',
    )

    assert decision.status_code == 409
    assert decision.data['code'] == 'stale_source_documents'
    assert RequirementImpactDraft.objects.get(pk=created.data['id']).status == 'pending'


def test_impact_draft_list_has_stable_status_filtered_pagination():
    owner = make_user('impact-pagination-owner')
    project = Project.objects.create(name='Impact pagination project', owner=owner)
    before = make_document(project, owner, 'Pagination before', 'Before.\n')
    after = make_document(project, owner, 'Pagination after', 'After.\n')
    drafts = [RequirementImpactDraft.objects.create(
        project=project,
        before_document=before,
        after_document=after,
        before_document_id_snapshot=before.pk,
        after_document_id_snapshot=after.pk,
        before_document_title=before.title,
        after_document_title=after.title,
        before_text_sha256='a' * 64,
        after_text_sha256='b' * 64,
        evidence={'difference': {'added': [str(index)]}},
        created_by=owner,
        created_by_name=owner.username,
        status='approved' if index == 0 else 'pending',
    ) for index in range(101)]
    client = client_for(owner)

    first = client.get('/api/requirement-analysis/impact/drafts/', {
        'project_id': project.pk, 'page': 1, 'page_size': 100,
    })
    second = client.get('/api/requirement-analysis/impact/drafts/', {
        'project_id': project.pk, 'page': 2, 'page_size': 100,
    })
    pending = client.get('/api/requirement-analysis/impact/drafts/', {
        'project_id': project.pk, 'page': 1, 'page_size': 100, 'status': 'pending',
    })
    invalid_status = client.get('/api/requirement-analysis/impact/drafts/', {
        'project_id': project.pk, 'status': 'queued',
    })

    assert first.status_code == second.status_code == pending.status_code == 200
    assert invalid_status.status_code == 400
    assert (first.data['count'], first.data['page'], first.data['page_size']) == (101, 1, 100)
    assert (second.data['count'], second.data['page'], second.data['page_size']) == (101, 2, 100)
    assert len(first.data['items']) == 100
    assert len(second.data['items']) == 1
    assert second.data['items'][0]['id'] == drafts[0].pk
    assert first.data['items'][-1]['id'] > second.data['items'][0]['id']
    assert pending.data['count'] == 100
    assert len(pending.data['items']) == 100
    owner = make_user('impact-empty-owner')
    project = Project.objects.create(name='Empty text project', owner=owner)
    before = make_document(project, owner, 'Empty old', '')
    after = make_document(project, owner, 'Text new', 'New text')

    response = client_for(owner).post('/api/requirement-analysis/impact/compare/', {
        'project_id': project.pk,
        'before_document_id': before.pk,
        'after_document_id': after.pk,
    }, format='json')

    assert response.status_code == 400
    assert SavedTestCase.objects.count() == 0
    assert GeneratedTestCase.objects.count() == 0
