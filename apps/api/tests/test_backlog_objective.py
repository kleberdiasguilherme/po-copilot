"""Objetivo, metrica e horizonte no item e no CSV (F4-S4 -> F5-S1, US-069,
US-070, US-071). Sem banco."""

import uuid

import pytest
from pydantic import ValidationError

from app.backlog import BacklogImportError, ItemCreate, ItemPatch, parse_csv, values_of


def test_csv_objective_column_and_its_alias_link_by_title() -> None:
    for header in ("objective", "objective metric"):
        parsed = parse_csv(f"title,{header}\nExports,  Activation   +10%  \n")
        row = parsed.rows[0]
        assert row.objective_title == "Activation +10%"
        assert row.metric_name is None


def test_csv_metric_is_its_own_column_now() -> None:
    parsed = parse_csv("title,objective,Metric\nExports,Activation +10%,Weekly active teams\n")
    row = parsed.rows[0]
    assert row.objective_title == "Activation +10%"
    assert row.metric_name == "Weekly active teams"


def test_csv_objective_or_metric_longer_than_200_characters_is_refused() -> None:
    with pytest.raises(BacklogImportError) as exc:
        parse_csv("title,objective\nExports," + "x" * 201 + "\n")
    assert exc.value.errors == ["Row 1: objective is longer than 200 characters"]
    with pytest.raises(BacklogImportError) as exc:
        parse_csv("title,metric\nExports," + "x" * 201 + "\n")
    assert exc.value.errors == ["Row 1: metric is longer than 200 characters"]


def test_csv_horizon_column() -> None:
    parsed = parse_csv("title,horizon\nA,Now\nB,later\nC,\n")
    assert [r.fields.horizon for r in parsed.rows] == ["now", "later", None]
    with pytest.raises(BacklogImportError) as exc:
        parse_csv("title,roadmap\nA,someday\n")
    assert exc.value.errors == ["Row 1: horizon must be now, next or later"]


def test_horizon_and_links_are_item_fields() -> None:
    objective = uuid.uuid4()
    item = ItemCreate.model_validate(
        {"title": "A", "horizon": "next", "objective_id": str(objective)}
    )
    assert values_of(item) == {"title": "A", "horizon": "next", "objective_id": objective}
    with pytest.raises(ValidationError):
        ItemCreate.model_validate({"title": "A", "horizon": "soon"})
    # Num PATCH, null tira o item do roadmap ou desfaz a ligacao.
    patch = ItemPatch.model_validate({"horizon": None, "metric_id": None})
    assert values_of(patch) == {"horizon": None, "metric_id": None}


def test_free_text_objective_is_no_longer_accepted() -> None:
    with pytest.raises(ValidationError):
        ItemCreate.model_validate({"title": "A", "objective": "Churn below 3%"})
