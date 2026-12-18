"""The eval dataset (US-075): at least 20 valid cases per module, and the
seeds of F0B, F1, F2 and F5 consolidated into the module files."""

import json
from pathlib import Path

import pytest

from evals.cases import CASES_DIR, MIN_CASES, MODULES, load_cases, validate_case
from evals.check import validate_dataset
from evals.context import FIXTURES_DIR


def _jsonl(name: str) -> list[dict]:
    lines = (CASES_DIR / name).read_text(encoding="utf-8").splitlines()
    return [json.loads(x) for x in lines if x.strip()]


# Gherkin (US-075): every module has a dataset.
@pytest.mark.parametrize("module", MODULES)
def test_every_module_has_at_least_20_valid_cases(module: str, ctx) -> None:
    cases = load_cases(module)
    assert len(cases) >= MIN_CASES
    for case in cases:
        assert validate_case(case, ctx) == [], case["id"]


def test_the_whole_dataset_validates(ctx) -> None:
    assert validate_dataset(ctx) == []


def test_case_ids_are_unique_across_modules() -> None:
    ids = [c["id"] for m in MODULES for c in load_cases(m)]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("module", MODULES)
def test_cases_carry_type_and_difficulty_tags(module: str) -> None:
    cases = load_cases(module)
    assert {c["difficulty"] for c in cases} >= {"easy", "hard"}
    assert len({t for c in cases for t in c["tags"]}) >= 5


def test_story_seeds_are_consolidated() -> None:
    story = {c["id"]: c for c in load_cases("story")}
    for seed in _jsonl("user_story_seed.jsonl"):
        case = story[seed["id"]]
        assert case["input"]["description"] == seed["description"]
        assert set(seed["tags"]) <= set(case["tags"])
    for seed in _jsonl("user_story_evidence.jsonl"):
        case = story[seed["id"]]
        assert case["input"]["description"] == seed["description"]
        assert case["input"]["documents"] == seed["documents"]
        assert case["input"]["context"] == seed["context"]


def test_rag_seeds_are_consolidated() -> None:
    rag = {c["id"]: c for c in load_cases("rag")}
    for seed in _jsonl("rag_seed.jsonl"):
        case = rag[seed["id"]]
        assert case["input"]["question"] == seed["question"]
        assert case["expected"]["not_found"] is (seed["expected"] == "not_found")
        assert case["expected"].get("document") == seed.get("document")
        assert case["expected"].get("facts_any") == seed.get("facts_any")


def test_roadmap_seeds_are_consolidated() -> None:
    fixture = json.loads((FIXTURES_DIR / "roadmap" / "roadmaps_synthetic.json").read_text("utf-8"))
    by_prefix = {c["id"].split("-")[0]: c for c in load_cases("roadmap")}
    for seed in fixture["cases"]:
        case = by_prefix[seed["id"]]
        for key in ("objectives", "metrics", "items", "risks", "decisions"):
            assert case["input"][key] == seed[key], (seed["id"], key)


def test_backlog_seed_is_consolidated() -> None:
    import csv

    path = FIXTURES_DIR / "backlog" / "backlog_synthetic.csv"
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    b01 = next(c for c in load_cases("backlog") if c["id"] == "b01-synthetic-rice-risk-deps")
    items = {i["item_id"]: i for i in b01["input"]["items"]}
    assert set(items) == {r["id"] for r in rows}
    for row in rows:
        item = items[row["id"]]
        assert item["title"] == row["title"]
        for key in ("reach", "impact", "confidence", "effort"):
            assert item[key] == float(row[key])
        assert item.get("risk") == (row["risk"] or None)
        assert item.get("dependencies", []) == ([row["depends_on"]] if row["depends_on"] else [])


def test_feedback_cases_never_put_labels_in_what_the_app_sees() -> None:
    # A case may select rows by planted label, but its input only names the
    # dataset and the selection; the labels file is read by the checks only.
    for case in load_cases("feedback"):
        assert set(case["input"]) == {"dataset", "select"}


def test_invalid_cases_are_reported(ctx) -> None:
    bad = {
        "id": "x",
        "module": "rag",
        "input": {"question": "q", "documents": ["missing.md"]},
        "expected": {"not_found": True, "document": "missing.md"},
        "tags": ["t"],
        "difficulty": "easy",
    }
    problems = validate_case(bad, ctx)
    assert "unknown document missing.md" in problems
    assert any("names none" in p for p in problems)
    bad_roadmap = dict(load_cases("roadmap")[0])
    bad_roadmap["expected"] = {"blocked": {}}
    assert any("the rule gives" in p for p in validate_case(bad_roadmap, ctx))


def test_fixture_dir_is_the_real_one() -> None:
    assert (FIXTURES_DIR / "rag_docs" / "subscription-policy.md").is_file()
    assert Path(CASES_DIR).name == "cases"
