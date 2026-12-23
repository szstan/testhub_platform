import hashlib

from django.db import transaction
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.requirement_analysis.models import RequirementDocument, RequirementImpactDraft
from apps.projects.access import user_can_write_project

from .impact_analysis import (
    ImpactAnalysisError,
    analyze_document_impact,
    list_impact_sources,
    visible_project_for_user,
)
from .quality_metrics import project_generation_quality


class ProjectRequestSerializer(serializers.Serializer):
    project_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)


class ImpactDraftListQuerySerializer(ProjectRequestSerializer):
    page = serializers.IntegerField(min_value=1, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=100, default=100)
    status = serializers.ChoiceField(choices=('pending', 'approved', 'rejected'), required=False)


class ImpactCompareRequestSerializer(ProjectRequestSerializer):
    before_document_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    after_document_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)

    def validate(self, attrs):
        if attrs['before_document_id'] == attrs['after_document_id']:
            raise serializers.ValidationError({'after_document_id': 'Select two different documents.'})
        return attrs


class ImpactDraftCreateSerializer(ImpactCompareRequestSerializer):
    pass


class ImpactDraftDecisionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=('approved', 'rejected'))
    reason = serializers.CharField(trim_whitespace=True, min_length=1, max_length=4000)


def _project_id(request):
    serializer = ProjectRequestSerializer(data=request.query_params)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data['project_id']


def _source_hash(document):
    return hashlib.sha256((document.extracted_text or '').encode('utf-8')).hexdigest()


def _draft_payload(draft, user):
    evidence = draft.evidence if isinstance(draft.evidence, dict) else {}
    can_decide = (
        draft.status == 'pending'
        and draft.created_by_id != user.pk
        and user_can_write_project(user, draft.project)
    )
    return {
        'id': draft.pk,
        'project_id': draft.project_id,
        'before_document': {
            'id': draft.before_document_id_snapshot,
            'title': draft.before_document_title,
        },
        'after_document': {
            'id': draft.after_document_id_snapshot,
            'title': draft.after_document_title,
        },
        'status': draft.status,
        'created_by': draft.created_by_name,
        'created_at': draft.created_at,
        'decided_by': draft.decided_by_name,
        'decided_at': draft.decided_at,
        'decision_reason': draft.decision_reason,
        'can_decide': can_decide,
        'review_draft': evidence.get('review_draft', {}),
        'manual_links': evidence.get('manual_links', {}),
        'execution_links': evidence.get('execution_links', {}),
        'difference': evidence.get('difference', {}),
        'suggestions': evidence.get('suggestions', []),
        'explicitly_linked_cases': evidence.get('explicitly_linked_cases', {}),
        'candidate_cases': evidence.get('candidate_cases', {}),
        'basis': evidence.get('basis', {}),
    }


@extend_schema(parameters=[ImpactDraftListQuerySerializer], responses=OpenApiTypes.OBJECT)
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def impact_drafts(request):
    serializer = ImpactDraftListQuerySerializer(data=request.query_params)
    serializer.is_valid(raise_exception=True)
    values = serializer.validated_data
    project = visible_project_for_user(request.user, values['project_id'])
    if project is None:
        raise NotFound('Project not found or not accessible.')
    drafts = RequirementImpactDraft.objects.filter(project=project).select_related(
        'project', 'created_by', 'decided_by',
    )
    if values.get('status'):
        drafts = drafts.filter(status=values['status'])
    count = drafts.count()
    page = values['page']
    page_size = values['page_size']
    start = (page - 1) * page_size
    items = drafts.order_by('-created_at', '-id')[start:start + page_size]
    return Response({
        'items': [_draft_payload(draft, request.user) for draft in items],
        'count': count,
        'page': page,
        'page_size': page_size,
    })


@extend_schema(request=ImpactDraftCreateSerializer, responses=OpenApiTypes.OBJECT)
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def create_impact_draft(request):
    serializer = ImpactDraftCreateSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    values = serializer.validated_data
    project = visible_project_for_user(request.user, values['project_id'])
    if project is None:
        raise NotFound('Project not found or not accessible.')
    if not user_can_write_project(request.user, project):
        raise PermissionDenied('Project write permission is required to save a review draft.')

    with transaction.atomic():
        documents = list(RequirementDocument.objects.select_for_update().filter(
            project=project,
            pk__in=[values['before_document_id'], values['after_document_id']],
        ).only('id', 'title', 'extracted_text'))
        documents_by_id = {document.pk: document for document in documents}
        before = documents_by_id.get(values['before_document_id'])
        after = documents_by_id.get(values['after_document_id'])
        if before is None or after is None:
            raise NotFound('Requirement documents were not found in the accessible project.')
        try:
            result = analyze_document_impact(request.user, **values)
        except ImpactAnalysisError as exc:
            raise serializers.ValidationError({'detail': str(exc)}) from exc
        if result is None:
            raise NotFound('Project or requirement documents are no longer accessible.')
        evidence = {
            'basis': {
                'analysis_version': 'impact-rules-v1',
                'before_document_id': before.pk,
                'after_document_id': after.pk,
                'before_text_sha256': _source_hash(before),
                'after_text_sha256': _source_hash(after),
            },
            'manual_links': result['manual_links'],
            'execution_links': result['execution_links'],
            'review_draft': result['review_draft'],
            'difference': result['difference'],
            'suggestions': result['suggestions'],
            'explicitly_linked_cases': result['explicitly_linked_cases'],
            'candidate_cases': result['candidate_cases'],
        }
        draft = RequirementImpactDraft.objects.create(
            project=project,
            before_document=before,
            after_document=after,
            before_document_id_snapshot=before.pk,
            after_document_id_snapshot=after.pk,
            before_document_title=before.title,
            after_document_title=after.title,
            before_text_sha256=evidence['basis']['before_text_sha256'],
            after_text_sha256=evidence['basis']['after_text_sha256'],
            evidence=evidence,
            created_by=request.user,
            created_by_name=request.user.get_username(),
        )
    return Response(_draft_payload(draft, request.user), status=status.HTTP_201_CREATED)


@extend_schema(request=ImpactDraftDecisionSerializer, responses=OpenApiTypes.OBJECT)
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def decide_impact_draft(request, draft_id):
    serializer = ImpactDraftDecisionSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    values = serializer.validated_data
    with transaction.atomic():
        draft = RequirementImpactDraft.objects.select_for_update().select_related(
            'project', 'created_by',
        ).filter(pk=draft_id).first()
        if draft is None or visible_project_for_user(request.user, draft.project_id) is None:
            raise NotFound('Impact draft not found or not accessible.')
        if not user_can_write_project(request.user, draft.project):
            raise PermissionDenied('Project write permission is required to decide this draft.')
        if draft.created_by_id == request.user.pk:
            raise PermissionDenied('The draft creator cannot approve or reject their own draft.')
        if draft.status != 'pending':
            return Response({'detail': 'This impact draft has already been decided.'}, status=status.HTTP_409_CONFLICT)

        if values['decision'] == 'approved':
            current_documents = list(RequirementDocument.objects.select_for_update().filter(
                project_id=draft.project_id,
                pk__in=[draft.before_document_id_snapshot, draft.after_document_id_snapshot],
            ).only('id', 'title', 'extracted_text'))
            documents_by_id = {document.pk: document for document in current_documents}
            before = documents_by_id.get(draft.before_document_id_snapshot)
            after = documents_by_id.get(draft.after_document_id_snapshot)
            if (
                before is None or after is None
                or before.title != draft.before_document_title
                or after.title != draft.after_document_title
                or _source_hash(before) != draft.before_text_sha256
                or _source_hash(after) != draft.after_text_sha256
            ):
                return Response({
                    'detail': 'Source requirement documents changed or are no longer available; recompute the draft before approval.',
                    'code': 'stale_source_documents',
                }, status=status.HTTP_409_CONFLICT)

        decided_at = timezone.now()
        updated = RequirementImpactDraft.objects.filter(pk=draft.pk, status='pending').update(
            status=values['decision'],
            decided_by=request.user,
            decided_by_name=request.user.get_username(),
            decision_reason=values['reason'],
            decided_at=decided_at,
            updated_at=decided_at,
        )
        if updated != 1:
            return Response({'detail': 'This impact draft has already been decided.'}, status=status.HTTP_409_CONFLICT)
        draft.refresh_from_db()
    return Response(_draft_payload(draft, request.user))


@extend_schema(parameters=[ProjectRequestSerializer], responses=OpenApiTypes.OBJECT)
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def impact_sources(request):
    project_id = _project_id(request)

    project, documents = list_impact_sources(request.user, project_id)
    if project is None:
        raise NotFound('Project not found or not accessible.')
    return Response({'project': {'id': project.pk, 'name': project.name}, 'documents': documents})


@extend_schema(request=ImpactCompareRequestSerializer, responses=OpenApiTypes.OBJECT)
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def compare_requirement_impact(request):
    serializer = ImpactCompareRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    try:
        result = analyze_document_impact(request.user, **serializer.validated_data)
    except ImpactAnalysisError as exc:
        raise serializers.ValidationError({'detail': str(exc)}) from exc
    if result is None:
        raise NotFound('Project or requirement documents not found in the accessible project.')
    return Response(result)


@extend_schema(parameters=[ProjectRequestSerializer], responses=OpenApiTypes.OBJECT)
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def generation_quality(request):
    project_id = _project_id(request)

    project = visible_project_for_user(request.user, project_id)
    if project is None:
        raise NotFound('Project not found or not accessible.')
    return Response(project_generation_quality(project))
