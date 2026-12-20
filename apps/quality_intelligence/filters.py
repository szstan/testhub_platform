"""Query parameter filters shared by quality-intelligence list endpoints."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from rest_framework.exceptions import ValidationError

from apps.quality_intelligence.services.redaction import bound_text, redact_text


def _date_value(value: str, field: str) -> datetime:
    try:
        parsed = parse_datetime(value)
        if parsed is None:
            date_value = parse_date(value)
            if date_value is None:
                raise ValueError('invalid date format')
            parsed = datetime.combine(date_value, datetime.min.time())
        if timezone.is_naive(parsed):
            parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
        return parsed
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValidationError({field: f"invalid ISO date/datetime: {value}"}) from exc


def apply_quality_filters(queryset: Any, params: Any, *, date_field: str = "created_at"):
    """Apply bounded, explicit filters; unknown parameters are ignored."""

    direct_fields = {field.name for field in queryset.model._meta.get_fields()}
    for field in (
        "source_type",
        "source_scope",
        "quality_status",
        "source_status",
        "project_type",
        "project_id",
        "environment_fingerprint",
        "taxonomy_code",
        "outcome",
        "reliability_status",
        "verdict",
        "metric_key",
    ):
        value = params.get(field)
        if value not in (None, "") and field in direct_fields:
            queryset = queryset.filter(**{field: value})
    run_id = params.get("run_id") or params.get("run")
    if run_id not in (None, "") and "run" in direct_fields:
        queryset = queryset.filter(run_id=run_id)
    profile_id = params.get("profile_id") or params.get("profile")
    if profile_id not in (None, "") and "profile" in direct_fields:
        queryset = queryset.filter(profile_id=profile_id)

    resolved = params.get("resolved")
    if resolved not in (None, "") and "resolved_at" in direct_fields:
        if str(resolved).lower() not in {"true", "false"}:
            raise ValidationError({"resolved": "must be true or false"})
        queryset = queryset.filter(resolved_at__isnull=str(resolved).lower() == "false")
    search = params.get("search")
    if search not in (None, ""):
        search = bound_text(redact_text(search, max_length=255), 255)
        if hasattr(queryset.model, "name"):
            queryset = queryset.filter(name__icontains=search)
        elif hasattr(queryset.model, "test_key"):
            queryset = queryset.filter(test_key__icontains=search)
    for param, lookup in (("created_after", "gte"), ("created_before", "lte")):
        value = params.get(param)
        if value in (None, "") or date_field not in direct_fields:
            continue
        bound = _date_value(value, param)
        date_only = isinstance(value, str) and len(value) == 10 and value[4] == '-' and value[7] == '-'
        if param == "created_before" and date_only:
            # Date pickers send an inclusive calendar day; use the next midnight
            # as an exclusive bound so records later on that day remain visible.
            try:
                end_of_day = timezone.make_aware(
                    datetime.combine(bound.date() + timedelta(days=1), datetime.min.time()),
                    timezone.get_current_timezone(),
                )
            except (ValueError, OverflowError) as exc:
                raise ValidationError({param: 'date upper bound exceeds the supported range'}) from exc
            queryset = queryset.filter(**{f"{date_field}__lt": end_of_day})
            continue
        queryset = queryset.filter(**{f"{date_field}__{lookup}": bound})
    return queryset


__all__ = ["apply_quality_filters"]
