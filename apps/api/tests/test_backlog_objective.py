"""Objetivo ou metrica do item, sem banco (F4-S4, US-069)."""

import pytest

from app.backlog import BacklogImportError, ItemCreate, parse_csv, values_of


def test_csv_objective_column_and_its_aliases() -> None:
    for header in ("objective", "Metric", "objective metric"):
        parsed = parse_csv(f"title,{header}\nExports,Activation +10%\n")
        assert parsed.rows[0].fields.objective == "Activation +10%"
        assert parsed.ignored_columns == []


def test_csv_objective_longer_than_200_characters_is_refused() -> None:
    with pytest.raises(BacklogImportError) as exc:
        parse_csv("title,objective\nExports," + "x" * 201 + "\n")
    assert exc.value.errors == ["Row 1: objective is longer than 200 characters"]


def test_blank_objective_is_no_value() -> None:
    item = ItemCreate.model_validate({"title": "A", "objective": "   "})
    assert item.objective is None
    assert values_of(item) == {"title": "A", "objective": None}
