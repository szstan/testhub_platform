#!/usr/bin/env python3
"""Classify an existing OpenAPI diff for offline migration triage.

This utility never generates an OpenAPI document and never changes the release
checker. It reuses api_contract_check.find_breaking_changes and refuses to emit
results unless the supplied historical diff matches exactly.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import yaml

try:  # Direct script execution and package import from its regression tests.
    from scripts.api_contract_check import METHODS, _load, find_breaking_changes
except ModuleNotFoundError as exc:  # pragma: no cover - direct CLI import path
    if exc.name not in {"scripts", "scripts.api_contract_check"}:
        raise
    from api_contract_check import METHODS, _load, find_breaking_changes


HISTORY_HEADER = "OpenAPI breaking changes detected:"
OPERATION_RE = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE|OPTIONS|HEAD|TRACE)\s+(/\S+)")
COMPONENT_REF_RE = re.compile(r"^component schema removed: (.+)$")

# These are checker finding families. They explain the shape of the diff; they
# are not claims about the serializer, runtime, database, or deployed callers.
CAUSES: dict[str, tuple[str, str]] = {
    "component schema removed": (
        "公共组件从 OpenAPI components.schemas 中移除",
        "重新生成 SDK 并查找旧类型的直接引用；再用运行时响应确认类型是否仍在使用。",
    ),
    "path removed": (
        "路径从 OpenAPI 文档中移除",
        "停止调用旧路径，并按当前 API 文档迁移；用旧客户端调用记录确认是否仍有调用方。",
    ),
    "operation removed": (
        "HTTP 操作从 OpenAPI 文档中移除",
        "将调用迁移到已发布的替代操作，并核对鉴权、归属、排序及返回值。",
    ),
    "operation ID changed": (
        "operationId 变化，可能影响按名称生成的 SDK 方法",
        "重新生成 SDK，核对生成方法名和调用点；HTTP 路径是否可用需单独验证。",
    ),
    "parameter removed": (
        "请求参数从操作声明中移除",
        "检查旧调用是否发送该参数；根据当前实现决定删除参数或补回契约声明。",
    ),
    "required parameter added": (
        "请求参数新增必填约束",
        "更新调用方以提供该参数，并用缺失值与有效值请求验证服务器行为。",
    ),
    "request body became required": (
        "请求体新增必填约束",
        "确认请求体生成及发送逻辑；用缺省和完整请求体验证真实 HTTP 行为。",
    ),
    "response status removed": (
        "响应状态码从操作声明中移除",
        "检查客户端状态码分支和真实响应；补充或更新错误处理与契约声明。",
    ),
    "media type removed": (
        "请求或响应声明移除一种媒体类型",
        "核对调用方发送的 Content-Type 或读取的响应类型，再验证当前服务器支持的媒体类型。",
    ),
    "additional properties disallowed": (
        "请求 schema 开始拒绝未声明字段",
        "检查旧调用发送的额外字段；按当前请求 schema 清理 payload 并用 HTTP 请求验证。",
    ),
    "required response field made optional": (
        "响应字段从必填变为可选",
        "客户端需容忍字段缺失或空值；用响应样本确认运行时是否会省略该字段。",
    ),
    "required field added": (
        "schema 新增必填字段",
        "若属于请求，更新请求构造并验证旧客户端；若属于组件，核对被引用操作和 SDK。",
    ),
    "property removed": (
        "schema 字段从旧文档到当前文档消失",
        "检查 serializer、嵌套摘要、别名和 to_representation；客户端不要强制依赖已消失字段。",
    ),
    "schema type changed": (
        "schema 字段类型变化",
        "核对序列化器和实际 JSON 类型，再更新客户端解析与生成模型。",
    ),
    "enum value added": (
        "枚举声明新增可返回值",
        "客户端将未知值作为未知状态处理，不得默认映射为成功；更新封闭枚举模型。",
    ),
    "enum value removed": (
        "枚举声明移除值",
        "核对它是请求允许值还是响应值；只在运行时确认后调整调用方校验。",
    ),
    "enum constraint removed": (
        "枚举约束从 schema 中消失",
        "核对服务器实际可接受或返回的值集合，再更新客户端枚举校验。",
    ),
    "enum constraint added": (
        "schema 新增枚举约束",
        "核对运行时允许值并更新调用方输入校验。",
    ),
    "validation constraint widened": (
        "响应 schema 的长度、数量或数值边界声明放宽",
        "不要仅凭生成文档推断运行时边界；核对模型、数据库后端和有效边界样本。",
    ),
    "validation constraint tightened": (
        "请求 schema 的长度、数量或数值边界声明收紧",
        "核对实际 validator，并测试边界值；更新超出新边界的旧调用。",
    ),
    "validation pattern changed": (
        "字段正则声明变化",
        "比较新旧表达式并用实际有效、无效值验证；不要猜测正则背后的产品规则。",
    ),
}


def parse_historical(text: str) -> list[tuple[int, str]]:
    """Return (1-based physical source line, exact diff text) pairs."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != HISTORY_HEADER:
        raise ValueError(f"historical diff must start with {HISTORY_HEADER!r}")
    result: list[tuple[int, str]] = []
    for line_number, line in enumerate(lines[1:], start=2):
        if not line.startswith("- ") or not line[2:].strip():
            raise ValueError(f"malformed historical diff at line {line_number}")
        result.append((line_number, line[2:]))
    return result


def _resolve_pointer(document: dict[str, Any], reference: str) -> Any:
    if not reference.startswith("#/"):
        return None
    value: Any = document
    try:
        for segment in reference[2:].split("/"):
            key = unquote(segment).replace("~1", "/").replace("~0", "~")
            value = value[key]
    except (KeyError, TypeError):
        return None
    return value


def _collect_schema_refs(value: Any, document: dict[str, Any], found: set[str], followed: set[str]) -> None:
    if isinstance(value, list):
        for item in value:
            _collect_schema_refs(item, document, found, followed)
        return
    if not isinstance(value, dict):
        return
    reference = value.get("$ref")
    if isinstance(reference, str) and reference.startswith("#/"):
        segments = [unquote(segment) for segment in reference[2:].split("/")]
        if len(segments) >= 3 and segments[0] == "components" and segments[1] == "schemas":
            found.add(segments[2].replace("~1", "/").replace("~0", "~"))
        if reference not in followed:
            followed.add(reference)
            _collect_schema_refs(_resolve_pointer(document, reference), document, found, followed)
    for key, child in value.items():
        if key != "$ref":
            _collect_schema_refs(child, document, found, followed)


def component_operation_map(*documents: dict[str, Any]) -> dict[str, set[str]]:
    """Map each schema component to operations that reference it transitively."""
    result: dict[str, set[str]] = defaultdict(set)
    for document in documents:
        for path, path_item in (document.get("paths") or {}).items():
            if not isinstance(path_item, dict):
                continue
            for method in METHODS:
                operation = path_item.get(method)
                if not isinstance(operation, dict):
                    continue
                operation_name = f"{method.upper()} {path}"
                refs: set[str] = set()
                _collect_schema_refs(path_item.get("parameters") or [], document, refs, set())
                _collect_schema_refs(operation, document, refs, set())
                for name in refs:
                    result[name].add(operation_name)
    return result


def operation_names_by_path(*documents: dict[str, Any]) -> dict[str, list[str]]:
    result: dict[str, set[str]] = defaultdict(set)
    for document in documents:
        for path, path_item in (document.get("paths") or {}).items():
            if isinstance(path_item, dict):
                result[path].update(f"{method.upper()} {path}" for method in METHODS if method in path_item)
    return {path: sorted(names) for path, names in result.items()}


def _kind_and_label(raw: str) -> tuple[str, str]:
    kind, delimiter, label = raw.partition(": ")
    if not delimiter or kind not in CAUSES:
        raise ValueError(f"unrecognized checker finding: {raw}")
    return kind, label


def _component_name(kind: str, label: str) -> str | None:
    if kind == "component schema removed":
        match = COMPONENT_REF_RE.match(f"{kind}: {label}")
        return match.group(1) if match else None
    if label.startswith("component "):
        rest = label[len("component "):]
        return re.split(r"[.= ]", rest, maxsplit=1)[0]
    return None


def _scope_and_operations(
    raw: str, kind: str, label: str, component_ops: dict[str, set[str]], path_operations: dict[str, list[str]],
) -> tuple[str, list[str]]:
    component = _component_name(kind, label)
    if component is not None:
        return "public_component", sorted(component_ops.get(component, set()))

    match = OPERATION_RE.search(raw)
    operations = [f"{match.group(1)} {match.group(2)}"] if match else []
    if kind == "path removed":
        return "operation", path_operations.get(label.strip(), [f"PATH {label.strip()}"])
    if kind in {"operation removed", "operation ID changed"}:
        if not operations:
            raise ValueError(f"operation is missing from finding: {raw}")
        return "operation", operations
    if kind in {"parameter removed", "required parameter added", "request body became required"}:
        return "request", operations
    if kind in {"response status removed", "required response field made optional"}:
        return "response", operations
    if " request body " in f" {raw} " or " parameter " in f" {raw} ":
        return "request", operations
    if re.search(r"\bresponse(?:\s+\d{3})?\b", raw):
        return "response", operations
    if re.search(r"\brequest(?:\s+body)?\b", raw):
        return "request", operations
    raise ValueError(f"cannot classify request/response direction: {raw}")


def _schema_signature(raw: str, kind: str, label: str) -> str:
    signature = label.strip()
    operation = OPERATION_RE.search(signature)
    if operation and operation.start() == 0:
        signature = signature[operation.end():].strip()
    component = _component_name(kind, label)
    if component is not None:
        prefix = f"component {component}"
        signature = signature[len(prefix):].lstrip(" .") if signature.startswith(prefix) else ""
    signature = re.sub(r"^request body\s+[^. ]+", "", signature).lstrip(" .")
    signature = re.sub(r"^response\s+\d{3}\s+[^. ]+", "", signature).lstrip(" .")
    if kind in {"enum value added", "enum value removed"}:
        signature = signature.rsplit("=", 1)[0]
    if kind == "validation pattern changed" and signature.endswith(".pattern"):
        signature = signature[:-len(".pattern")]
    return signature or "(operation-level)"


def _classify_rows(
    computed: list[str], historical: list[tuple[int, str]], component_ops: dict[str, set[str]],
    path_operations: dict[str, list[str]], source_file: str,
) -> list[dict[str, Any]]:
    recorded = [raw for _, raw in historical]
    if computed != recorded:
        missing = len(set(computed) - set(recorded))
        extra = len(set(recorded) - set(computed))
        raise ValueError(
            f"historical mismatch: checker={len(computed)} rows, input={len(recorded)} rows, "
            f"checker-only={missing}, input-only={extra}"
        )

    rows: list[dict[str, Any]] = []
    for index, ((source_line, raw), expected) in enumerate(zip(historical, computed), start=1):
        if raw != expected:
            raise ValueError(f"historical order mismatch at source line {source_line}")
        kind, label = _kind_and_label(raw)
        scope, operations = _scope_and_operations(raw, kind, label, component_ops, path_operations)
        schema_signature = _schema_signature(raw, kind, label)
        rows.append({
            "item_id": f"P80-{index:04d}",
            "source_file": source_file,
            "source_line": source_line,
            "raw": raw,
            "scope": scope,
            "change_kind": kind,
            "candidate_root_cause_family": CAUSES[kind][0],
            "recommended_migration_action": CAUSES[kind][1],
            "cause_verification": "pending: checker output identifies the schema diff, not its implementation cause",
            "openapi_diff_status": "confirmed_by_exact_recomputation",
            "runtime_impact_status": "pending_runtime_and_legacy_caller_evidence",
            "affected_operations": operations,
            "schema_signature": schema_signature,
        })
    return rows


def _groups(rows: list[dict[str, Any]], field: str, prefix: str) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        key = row[field] if field == "change_kind" else f"{row['scope']}|{row['change_kind']}|{row['schema_signature']}"
        grouped[key].append(row)
    result = []
    for index, key in enumerate(sorted(grouped), start=1):
        members = grouped[key]
        kind = members[0]["change_kind"]
        group = {
            "group_id": f"{prefix}-{index:04d}",
            "group_key": key,
            "change_kind": kind,
            "candidate_root_cause_family": CAUSES[kind][0],
            "recommended_migration_action": CAUSES[kind][1],
            "count": len(members),
            "scopes": dict(sorted(Counter(item["scope"] for item in members).items())),
            "affected_operation_count": len({op for item in members for op in item["affected_operations"]}),
            "item_ids": [item["item_id"] for item in members],
        }
        if prefix == "SIG":
            group["affected_operations"] = sorted({op for item in members for op in item["affected_operations"]})
        result.append(group)
    return result


def build_report(
    previous: dict[str, Any], current: dict[str, Any], historical_text: str,
    historical_source: str = ".workflow/scratch/remaining-P80/mysql-historical.txt",
) -> dict[str, Any]:
    computed = find_breaking_changes(previous, current)
    historical = parse_historical(historical_text)
    component_ops = component_operation_map(previous, current)
    path_operations = operation_names_by_path(previous, current)
    rows = _classify_rows(computed, historical, component_ops, path_operations, historical_source)
    cause_groups = _groups(rows, "change_kind", "CAUSE")
    signatures = _groups(rows, "schema_signature", "SIG")
    cause_ids = {g['change_kind']: g['group_id'] for g in cause_groups}
    repeated = [g for g in signatures if g['count'] > 1]
    signature_ids = {item_id: g['group_id'] for g in repeated for item_id in g['item_ids']}
    for row in rows:
        row['cause_group_id'] = cause_ids[row['change_kind']]
        # Unique signatures are represented in the item only, not in a group.
        row['signature_group_id'] = signature_ids.get(row['item_id'])

    scope_counts = dict(sorted(Counter(row["scope"] for row in rows).items()))
    operation_names = sorted({op for row in rows for op in row["affected_operations"]})
    return {
        "format": "testhub-openapi-migration-triage-v1",
        "verification": {
            "reused_checker": "scripts.api_contract_check.find_breaking_changes",
            "historical_header_valid": True,
            "historical_rows": len(historical),
            "recomputed_rows": len(computed),
            "exact_ordered_match": True,
            "runtime_behavior_verified": False,
        },
        "summary": {
            "classified_items": len(rows),
            "scope_counts": scope_counts,
            "change_kind_counts": dict(sorted(Counter(row["change_kind"] for row in rows).items())),
            "affected_operation_count": len(operation_names),
            "cause_family_count": len(cause_groups),
            "repeated_signature_count": sum(1 for group in signatures if group["count"] > 1),
            "items_without_resolved_operation": sum(1 for row in rows if not row["affected_operations"]),
        },
        "cause_families": cause_groups,
        "repeated_signatures": repeated,
        "items": rows,
    }


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--current", required=True, type=Path)
    parser.add_argument("--historical", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        for source in (args.baseline, args.current, args.historical):
            if args.output.resolve() == source.resolve() or (args.output.exists() and args.output.samefile(source)):
                raise ValueError('output must not overwrite a contract input')
        previous = _load(args.baseline)
        current = _load(args.current)
        historical_text = args.historical.read_text(encoding="utf-8")
        report = build_report(previous, current, historical_text, args.historical.as_posix())
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f"OpenAPI migration triage failed: {exc}", file=sys.stderr)
        return 1

    try:
        report["sources"] = {
            key: {"path": path.as_posix(), "sha256": _sha256(path)}
            for key, path in (
                ("baseline", args.baseline),
                ("current", args.current),
                ("historical_diff", args.historical),
            )
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except OSError as exc:
        print(f"OpenAPI migration triage failed while writing output: {exc}", file=sys.stderr)
        return 1
    summary = report["summary"]
    print(
        "OpenAPI migration triage verified: "
        f"{summary['classified_items']} items; scopes={summary['scope_counts']}; "
        f"affected_operations={summary['affected_operation_count']}; output={args.output.as_posix()}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
