from __future__ import annotations

import pytest

from scripts.api_contract_check import find_breaking_changes
from scripts.openapi_migration_triage import build_report, main


def _historical(changes: list[str]) -> str:
    return "OpenAPI breaking changes detected:\n" + "".join(f"- {change}\n" for change in changes)


def test_classifies_request_response_and_transitive_public_component_changes():
    previous = {
        "paths": {
            "/items/": {
                "get": {"responses": {
                    "200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Wrapper"}}}},
                    "404": {},
                }},
                "post": {"requestBody": {"content": {"application/json": {"schema": {
                    "type": "object", "properties": {"name": {"type": "string"}},
                }}}}, "responses": {"201": {}}},
                "delete": {"responses": {"204": {}}},
            },
        },
        "components": {"schemas": {
            "Leaf": {"type": "string"},
            "Wrapper": {"type": "object", "properties": {"leaf": {"$ref": "#/components/schemas/Leaf"}}},
        }},
    }
    current = {
        "paths": {
            "/items/": {
                "get": {"responses": {
                    "200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Wrapper"}}}},
                }},
                "post": {"requestBody": {"required": True, "content": {"application/json": {"schema": {
                    "type": "object", "properties": {"name": {"type": "string"}},
                }}}}, "responses": {"201": {}}},
            },
        },
        "components": {"schemas": {
            "Leaf": {"type": "integer"},
            "Wrapper": {"type": "object", "properties": {"leaf": {"$ref": "#/components/schemas/Leaf"}}},
        }},
    }
    changes = find_breaking_changes(previous, current)
    report = build_report(previous, current, _historical(changes))

    assert report["verification"]["exact_ordered_match"] is True
    assert report["summary"]["classified_items"] == len(changes)
    assert {row["scope"] for row in report["items"]} >= {"request", "response", "public_component", "operation"}
    component_rows = [row for row in report["items"] if row["scope"] == "public_component"]
    assert component_rows
    assert all("GET /items/" in row["affected_operations"] for row in component_rows)
    assert all(row["recommended_migration_action"] for row in report["items"])
    assert any(row["raw"].startswith("request body became required:") and row["scope"] == "request" for row in report["items"])
    assert any(row["raw"].startswith("response status removed:") and row["scope"] == "response" for row in report["items"])
    assert any(row["raw"].startswith("operation removed:") and row["scope"] == "operation" for row in report["items"])


def test_repeated_signatures_keep_each_original_item_and_source_line():
    previous = {"paths": {
        "/alpha/": {"get": {"responses": {"200": {"content": {"application/json": {"schema": {
            "type": "object", "properties": {"legacy": {"type": "string"}},
        }}}}}}},
        "/beta/": {"get": {"responses": {"200": {"content": {"application/json": {"schema": {
            "type": "object", "properties": {"legacy": {"type": "string"}},
        }}}}}}},
    }}
    current = {"paths": {
        "/alpha/": {"get": {"responses": {"200": {"content": {"application/json": {"schema": {"type": "object"}}}}}}},
        "/beta/": {"get": {"responses": {"200": {"content": {"application/json": {"schema": {"type": "object"}}}}}}},
    }}
    changes = find_breaking_changes(previous, current)
    report = build_report(previous, current, _historical(changes))

    removed = [row for row in report["items"] if row["change_kind"] == "property removed"]
    repeated = [group for group in report["repeated_signatures"] if group["change_kind"] == "property removed"]
    assert len(removed) == 2
    assert len(repeated) == 1
    assert repeated[0]["count"] == 2
    assert repeated[0]["group_key"].endswith("|legacy")
    assert repeated[0]["item_ids"] == [row["item_id"] for row in removed]
    assert [row["source_line"] for row in removed] == [2, 3]
    assert [row["raw"] for row in removed] == changes


def test_refuses_a_historical_file_that_does_not_match_the_checker():
    previous = {"paths": {"/items/": {"get": {"responses": {"200": {}, "404": {}}}}}}
    current = {"paths": {"/items/": {"get": {"responses": {"200": {}}}}}}

    with pytest.raises(ValueError, match="historical mismatch"):
        build_report(previous, current, _historical(["response status removed: GET /other/ 404"]))


def test_path_removal_records_each_removed_operation():
    previous = {"paths": {"/gone/": {
        "get": {"responses": {"200": {}}},
        "post": {"responses": {"201": {}}},
    }}}
    current = {"paths": {}}
    changes = find_breaking_changes(previous, current)
    report = build_report(previous, current, _historical(changes))

    assert changes == ["path removed: /gone/"]
    assert report['items'][0]['signature_group_id'] is None
    assert report["items"][0]["affected_operations"] == ["GET /gone/", "POST /gone/"]


@pytest.mark.parametrize('output', ['old', 'new', 'log'])
def test_triage_never_overwrites_inputs(tmp_path, output):
    inputs = {name: tmp_path / name for name in ('old', 'new', 'log')}
    inputs['old'].write_text('{"paths": {"/gone/": {"get": {}}}}')
    inputs['new'].write_text('{"paths": {}}')
    inputs['log'].write_text(_historical(['path removed: /gone/']))
    before = inputs[output].read_bytes()
    assert main(['--baseline', str(inputs['old']), '--current', str(inputs['new']),
                 '--historical', str(inputs['log']), '--output', str(inputs[output])]) == 1
    assert inputs[output].read_bytes() == before


def test_does_not_claim_runtime_verification_from_a_schema_diff():
    old_schema = {"type": "object", "properties": {"legacy": {"type": "string"}}}
    new_schema = {"type": "object"}
    previous = {"paths": {"/items/": {"get": {"responses": {
        "200": {"content": {"application/json": {"schema": old_schema}}},
    }}}}}
    current = {"paths": {"/items/": {"get": {"responses": {
        "200": {"content": {"application/json": {"schema": new_schema}}},
    }}}}}
    changes = find_breaking_changes(previous, current)
    report = build_report(previous, current, _historical(changes))

    assert report["verification"]["runtime_behavior_verified"] is False
    assert {row["openapi_diff_status"] for row in report["items"]} == {"confirmed_by_exact_recomputation"}
    assert {row["runtime_impact_status"] for row in report["items"]} == {"pending_runtime_and_legacy_caller_evidence"}
