"""Access control helpers for quality-intelligence projections."""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.db import models
from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission, SAFE_METHODS


_SOURCE_PROJECT_MODELS: dict[str, tuple[str, str]] = {
    "API": ("apps.api_testing.models", "ApiProject"),
    "UI": ("apps.ui_automation.models", "UiProject"),
    "APP": ("apps.app_automation.models", "AppProject"),
    "PERF": ("apps.perf_testing.models", "PerfProject"),
}


def _source_model(source_type: Any):
    source_key = str(getattr(source_type, "value", source_type) or "").upper()
    module_name, model_name = _SOURCE_PROJECT_MODELS.get(source_key, ("", ""))
    if not module_name:
        return None
    module = __import__(module_name, fromlist=[model_name])
    return getattr(module, model_name)


class QualityIntelligenceEnabledPermission(BasePermission):
    """Hide derived quality APIs until the rollout flag is explicitly enabled."""

    def has_permission(self, request, view):
        if not getattr(settings, "QUALITY_INTELLIGENCE_ENABLED", False):
            raise NotFound()
        return True


def is_privileged(user: Any) -> bool:
    return bool(getattr(user, "is_staff", False) or getattr(user, "is_superuser", False))


def accessible_project_ids(user: Any, source_type: Any, *, project_type: Any = None) -> set[str] | None:
    """Resolve IDs within an explicit project namespace, never by numeric ID alone."""

    if is_privileged(user):
        return None
    if not getattr(user, "is_authenticated", False):
        return set()
    source_key = str(getattr(source_type, "value", source_type) or "").upper()
    domain = str(project_type or source_key).upper()
    if domain == "PROJECT" or (source_key == "CI" and domain == "CI"):
        from apps.projects.models import Project
        model = Project
    elif domain == source_key:
        model = _source_model(source_key)
    else:
        return set()
    if model is None:
        return set()
    try:
        queryset = model.objects.filter(
            models.Q(owner=user) | models.Q(members=user)
        ).distinct()
        return {str(value) for value in queryset.values_list("pk", flat=True)}
    except Exception:
        return set()


def can_write_quality_project(
    user: Any,
    source_type: Any,
    project_type: Any,
    project_id: Any,
) -> bool:
    """Check write access against the explicit project namespace."""

    if not getattr(user, "is_authenticated", False):
        return False
    source_key = str(getattr(source_type, "value", source_type) or "").upper()
    if source_key not in _SOURCE_PROJECT_MODELS and source_key not in {"EXECUTION", "CI"}:
        return False
    domain = str(project_type or "").upper()
    if domain == "PROJECT":
        from apps.projects.access import user_can_write_project
        from apps.projects.models import Project

        project_model = Project
    elif domain == source_key and source_key in _SOURCE_PROJECT_MODELS:
        project_model = _source_model(source_key)
    else:
        return False
    if project_model is None:
        return False
    try:
        project = project_model.objects.filter(pk=project_id).first()
    except Exception:
        return False
    if project is None:
        return False
    if domain == "PROJECT":
        return user_can_write_project(user, project)
    if is_privileged(user):
        return True
    try:
        return project.owner_id == user.pk or project.members.filter(pk=user.pk).exists()
    except Exception:
        return False


class QualityProjectWritePermission(BasePermission):
    """Keep derived-data mutations inside their original and mapped scopes."""

    message = '没有权限修改该项目的质量数据'

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        scope = obj if hasattr(obj, 'source_type') else (
            getattr(obj, 'run', None) or getattr(obj, 'profile', None)
        )
        if scope is None or not can_write_quality_project(
            request.user, scope.source_type, scope.project_type, scope.project_id,
        ):
            return False
        mapped_project = getattr(scope, 'mapped_project', None)
        if mapped_project is not None:
            from apps.projects.access import user_can_write_project
            return user_can_write_project(request.user, mapped_project)
        return True


def quality_project_filter(queryset: Any, user: Any, *, source_field: str = "source_type"):
    """Filter a quality queryset by its source type/project snapshot."""

    if is_privileged(user):
        return queryset
    if not getattr(user, "is_authenticated", False):
        return queryset.none()
    visible: list[models.Q] = []
    from apps.projects.models import Project

    global_ids = Project.objects.filter(models.Q(owner=user) | models.Q(members=user)).values('pk')
    visible.append(models.Q(project_type="PROJECT", project_id__in=global_ids))
    for source_type in _SOURCE_PROJECT_MODELS:
        model = _source_model(source_type)
        project_ids = model.objects.filter(models.Q(owner=user) | models.Q(members=user)).values('pk')
        visible.append(models.Q(
            **{source_field: source_type}, project_type=source_type, project_id__in=project_ids
        ))
    if not visible:
        return queryset.none()
    condition = visible.pop()
    for item in visible:
        condition |= item
    return queryset.filter(condition).exclude(project_id="")


def source_project_id(source_type: Any, execution: Any) -> str:
    """Resolve a source execution's project without writing to the source app."""

    source_key = str(getattr(source_type, "value", source_type) or "").upper()
    if source_key == "API":
        suite = getattr(execution, "test_suite", None)
        project_id = getattr(suite, "project_id", None) if suite is not None else None
        return str(project_id) if project_id not in (None, "") else ""
    if source_key == "CI":
        value = getattr(execution, "project_id", None)
        return str(value) if value not in (None, "") else ""
    if source_key in {"PERF", "UI"}:
        value = getattr(execution, "project_id", None)
        return str(value) if value not in (None, "") else ""
    test_case = getattr(execution, "test_case", None)
    project_id = getattr(test_case, "project_id", None) if test_case is not None else None
    if project_id in (None, ""):
        suite = getattr(execution, "test_suite", None)
        project_id = getattr(suite, "project_id", None) if suite is not None else None
    return str(project_id) if project_id not in (None, "") else ""


def source_execution_queryset(source_type: Any, execution_id: Any):
    """Return one source execution using a read-only queryset, if present."""

    source_key = str(getattr(source_type, "value", source_type) or "").upper()
    if source_key == "CI":
        from apps.executions.models import ExecutionJob

        return ExecutionJob.objects.select_related("project").filter(
            pk=execution_id, source_type="ci"
        ).first()
    if source_key == "API":
        from apps.api_testing.models import TestExecution

        return TestExecution.objects.select_related("test_suite", "test_suite__project").filter(pk=execution_id).first()
    if source_key == "UI":
        from apps.ui_automation.models import TestExecution

        return TestExecution.objects.select_related("project").filter(pk=execution_id).first()
    if source_key == "APP":
        from apps.app_automation.models import AppTestExecution

        return AppTestExecution.objects.select_related(
            "test_case__project", "test_suite__project"
        ).filter(pk=execution_id).first()
    if source_key == "PERF":
        from apps.perf_testing.models import PerfExecution

        return PerfExecution.objects.select_related("project").filter(pk=execution_id).first()
    return None


def can_access_source_execution(user: Any, source_type: Any, execution: Any) -> bool:
    if execution is None:
        return False
    project_id = source_project_id(source_type, execution)
    if not project_id:
        return False
    visible = accessible_project_ids(user, source_type)
    return visible is None or project_id in visible


__all__ = [
    "QualityIntelligenceEnabledPermission",
    "QualityProjectWritePermission",
    "accessible_project_ids",
    "can_access_source_execution",
    "can_write_quality_project",
    "is_privileged",
    "quality_project_filter",
    "source_execution_queryset",
    "source_project_id",
]
