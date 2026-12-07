from __future__ import annotations

from datetime import date

import pytest

from gridloom.engine.table import Table, from_records
from gridloom.errors import DataError
from gridloom.io import (
    load_table,
    read_csv_text,
    read_json_text,
    resolve_sample,
    to_markdown,
    write_table,
)


def test_csv_parsing_infers_types_and_skips_blank_lines():
    table = read_csv_text(
        "id,name,amount,ratio,flag,when\n"
        "1,Ada,120,0.5,true,2026-01-05\n"
        "2,Bo,,0.25,false,2026-01-06\n"
        "\n"
    )
    assert table.columns == ["id", "name", "amount", "ratio", "flag", "when"]
    assert table.rows[0]["id"] == 1
    assert table.rows[0]["amount"] == 120
    assert table.rows[0]["flag"] is True
    assert table.rows[0]["when"] == date(2026, 1, 5)
    assert table.rows[1]["amount"] is None
    assert table.dtypes["amount"] == "float" or table.dtypes["amount"] == "int"


def test_csv_sniffs_semicolons_and_deduplicates_headers():
    table = read_csv_text("a;a;b\n1;2;3\n")
    assert table.columns == ["a", "a_2", "b"]


def test_csv_ragged_rows_are_rejected():
    with pytest.raises(DataError):
        read_csv_text("a,b\n1,2,3\n")


def test_empty_csv_is_rejected():
    with pytest.raises(DataError):
        read_csv_text("")


def test_json_text_accepts_objects_and_arrays():
    objects = read_json_text('[{"a": 1, "b": "x"}, {"a": 2}]')
    assert objects.columns == ["a", "b"]
    assert objects.rows[1]["b"] is None

    arrays = read_json_text('{"columns": ["a", "b"], "rows": [[1, 2], [3, 4]]}')
    assert arrays.rows[1] == {"a": 3, "b": 4}

    with pytest.raises(DataError):
        read_json_text("{oops}")


def test_round_trip_csv(tmp_path):
    source = from_records(
        [{"id": 1, "name": "Ada", "when": date(2026, 1, 5)}, {"id": 2, "name": None, "when": None}]
    )
    target = tmp_path / "out.csv"
    write_table(source, target)
    reloaded = load_table(target)
    assert reloaded.columns == source.columns
    assert reloaded.rows[0]["when"] == date(2026, 1, 5)
    assert reloaded.rows[1]["name"] is None


def test_round_trip_json(tmp_path):
    source = from_records([{"id": 1, "when": date(2026, 1, 5)}])
    target = write_table(source, tmp_path / "out.json")
    reloaded = load_table(target)
    assert reloaded.rows[0]["when"] == "2026-01-05"


def test_markdown_output_truncates_and_marks_remaining_rows():
    table = from_records([{"a": i, "b": "x" * 200} for i in range(5)])
    text = to_markdown(table, limit=2)
    assert "| a | b |" in text
    assert "Showing 2 of 5 rows" in text
    assert "…" in text


def test_unsupported_formats_and_missing_files(tmp_path):
    with pytest.raises(DataError):
        load_table(tmp_path / "nope.csv")
    odd = tmp_path / "data.xlsx"
    odd.write_text("x", encoding="utf-8")
    with pytest.raises(DataError):
        load_table(odd)
    with pytest.raises(DataError):
        write_table(Table(columns=["a"], rows=[]), tmp_path / "out.xml")


def test_bare_sample_names_resolve():
    assert resolve_sample("orders").name == "orders.csv"
    assert resolve_sample("orders.csv").name == "orders.csv"
    with pytest.raises(DataError):
        resolve_sample("../secrets")
    with pytest.raises(DataError):
        resolve_sample("missing")


def test_sample_limit_is_enforced():
    with pytest.raises(DataError):
        load_table(resolve_sample("orders"), max_rows=1)
