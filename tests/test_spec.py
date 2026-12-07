from __future__ import annotations

import json

import pytest

from gridloom.engine.spec import parse_spec
from gridloom.errors import SpecError


def test_bare_step_list_is_accepted():
    spec = parse_spec([{"op": "limit", "n": 5}])
    assert spec.steps[0]["n"] == 5
    assert spec.source is None


def test_object_document_round_trips():
    raw = {
        "title": "t",
        "description": "d",
        "source": "orders.csv",
        "steps": [{"op": "drop", "columns": ["qty"]}],
    }
    spec = parse_spec(raw)
    assert spec.to_dict() == raw


def test_string_and_bytes_inputs_are_parsed():
    payload = json.dumps({"steps": [{"op": "limit", "n": 1}]})
    assert parse_spec(payload).steps[0]["n"] == 1
    assert parse_spec(payload.encode()).steps[0]["n"] == 1


def test_invalid_json_reports_position():
    with pytest.raises(SpecError) as excinfo:
        parse_spec("{steps: []}")
    assert "not valid JSON" in str(excinfo.value)


def test_unknown_top_level_key_is_named():
    with pytest.raises(SpecError) as excinfo:
        parse_spec({"steps": [], "dataset": "orders"})
    assert "dataset" in str(excinfo.value)


def test_unknown_op_lists_alternatives():
    with pytest.raises(SpecError) as excinfo:
        parse_spec([{"op": "transform"}])
    assert "transform" in str(excinfo.value)
    assert "filter" in str(excinfo.value)


def test_missing_and_unknown_keys_are_reported_with_step_index():
    with pytest.raises(SpecError) as excinfo:
        parse_spec([{"op": "filter"}])
    assert "step 1" in str(excinfo.value)
    assert "where" in str(excinfo.value)

    with pytest.raises(SpecError) as excinfo:
        parse_spec([{"op": "limit", "n": 1, "extra": True}])
    assert "extra" in str(excinfo.value)


def test_metrics_are_validated():
    with pytest.raises(SpecError):
        parse_spec([{"op": "aggregate", "metrics": []}])
    with pytest.raises(SpecError):
        parse_spec([{"op": "aggregate", "metrics": [{"agg": "sum"}]}])
    with pytest.raises(SpecError):
        parse_spec(
            [
                {
                    "op": "aggregate",
                    "metrics": [
                        {"name": "x", "agg": "sum", "column": "a"},
                        {"name": "x", "agg": "avg", "column": "a"},
                    ],
                }
            ]
        )


def test_sort_desc_length_must_match():
    with pytest.raises(SpecError):
        parse_spec([{"op": "sort", "by": ["a", "b"], "desc": [True]}])


def test_negative_limit_and_offset_are_rejected():
    with pytest.raises(SpecError):
        parse_spec([{"op": "limit", "n": -1}])
    with pytest.raises(SpecError):
        parse_spec([{"op": "offset", "n": True}])


def test_join_defaults_and_suffix_rules():
    spec = parse_spec(
        [
            {
                "op": "join",
                "right": "regions.csv",
                "left_on": "region",
                "right_on": "region",
            }
        ]
    )
    assert "how" not in spec.steps[0]  # applied as "left" at execution time
    with pytest.raises(SpecError):
        parse_spec(
            [
                {
                    "op": "join",
                    "right": "r.csv",
                    "left_on": "a",
                    "right_on": "b",
                    "suffix": "-bad",
                }
            ]
        )


def test_describe_is_human_readable():
    spec = parse_spec(
        [
            {"op": "filter", "where": "amount > 10"},
            {
                "op": "aggregate",
                "group_by": ["region"],
                "metrics": [{"name": "total", "agg": "sum", "column": "amount"}],
            },
        ]
    )
    lines = spec.describe()
    assert lines[0] == "filter rows where amount > 10"
    assert "total(amount)" in lines[1]
